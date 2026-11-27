from googleapiclient.errors import HttpError

PREFIX = "AI/"  # every label we create starts with this, so they are easy to find and remove


class LabelManager:
    """Finds, creates and applies Gmail labels without ever creating duplicates."""

    def __init__(self, service):
        self.service = service
        self._by_name = {}  # lower-case label name -> label id
        self._name_of = {}  # label id -> label name
        self.refresh()

    def refresh(self):
        """Re-read all labels from Gmail (the source of truth)."""
        resp = self.service.users().labels().list(userId="me").execute()
        labels = resp.get("labels", [])
        # Gmail label names are case-insensitive, so we compare in lower case
        self._by_name = {lb["name"].lower(): lb["id"] for lb in labels}
        self._name_of = {lb["id"]: lb["name"] for lb in labels}

    def ai_categories(self, label_ids):
        """Category names of the AI/ labels a message already carries, e.g. ['Orders']."""
        found = []
        for lid in label_ids:
            name = self._name_of.get(lid, "")
            if name.lower().startswith(PREFIX.lower()):
                found.append(name[len(PREFIX):])
        return found

    def has_ai_label(self, label_ids):
        """True if a message already carries any of our AI/ labels."""
        return bool(self.ai_categories(label_ids))

    def get_or_create(self, category):
        name = PREFIX + category
        key = name.lower()
        if key in self._by_name:                      # 1. reuse if it exists
            return self._by_name[key]
        body = {
            "name": name,
            "labelListVisibility": "labelShow",       # show in the left sidebar
            "messageListVisibility": "show",
        }
        try:
            label = self.service.users().labels().create(userId="me", body=body).execute()
        except HttpError as e:
            if e.resp.status == 409:                  # 2. it already exists after all
                self.refresh()
                if key in self._by_name:
                    return self._by_name[key]
            raise
        self._by_name[key] = label["id"]              # 3. remember the new one
        self._name_of[label["id"]] = name
        return label["id"]

    def apply(self, msg_id, category, star=False, archive=False):
        """Add the AI/<category> label and, only when asked, star and/or archive - in ONE Gmail call,
        so an email can never end up archived without its label."""
        label_id = self.get_or_create(category)
        body = {"addLabelIds": [label_id]}
        if star:
            body["addLabelIds"].append("STARRED")
        if archive:
            body["removeLabelIds"] = ["INBOX"]   # archive = leave the inbox; nothing is deleted
        self.service.users().messages().modify(userId="me", id=msg_id, body=body).execute()
        return label_id
