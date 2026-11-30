import base64
import logging

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from . import token_store

log = logging.getLogger("labeler.gmail")

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
CREDS_FILE = "credentials.json"


class AuthRequired(Exception):
    """The saved Gmail login is missing or expired and a person must log in again."""


def get_service(interactive=True):
    """Return a Gmail client.

    interactive=True  -> may open the browser for a login (manual runs, login.py)
    interactive=False -> never opens a browser; raises AuthRequired instead
                         (used by the background scheduler, where nobody is watching)
    """
    creds = None
    info = token_store.load()
    if info:
        try:
            creds = Credentials.from_authorized_user_info(info, SCOPES)
        except ValueError:
            creds = None  # saved token is incomplete: treat as not logged in
    new_login = False
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:
                creds = None  # token expired or revoked: a new login is needed
        else:
            creds = None
        if creds is None:
            if not interactive:
                raise AuthRequired("Gmail login missing or expired. Run: python login.py")
            flow = InstalledAppFlow.from_client_secrets_file(CREDS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
            new_login = True
    if new_login:
        saved_to = token_store.save(creds.to_json())
        log.info("Gmail login saved to %s", saved_to)
    return build("gmail", "v1", credentials=creds)


def list_message_ids(service, max_results=20):
    resp = service.users().messages().list(
        userId="me", maxResults=max_results, labelIds=["INBOX"]
    ).execute()
    return [m["id"] for m in resp.get("messages", [])]


def _decode(data):
    data += "=" * (-len(data) % 4)  # Gmail sometimes omits base64 padding
    return base64.urlsafe_b64decode(data.encode("ascii")).decode("utf-8", errors="replace")


def _walk_parts(payload):
    """Yield (mime_type, text) for every leaf part of a message."""
    if payload.get("parts"):
        for part in payload["parts"]:
            yield from _walk_parts(part)
    elif payload.get("body", {}).get("data"):
        yield payload.get("mimeType", ""), _decode(payload["body"]["data"])


def get_message(service, msg_id):
    msg = service.users().messages().get(
        userId="me", id=msg_id, format="full"
    ).execute()
    headers = {h["name"].lower(): h["value"] for h in msg["payload"]["headers"]}
    plain, html = "", ""
    for mime, text in _walk_parts(msg["payload"]):
        if mime == "text/plain" and not plain:
            plain = text
        elif mime == "text/html" and not html:
            html = text
    return {
        "id": msg_id,
        "from": headers.get("from", ""),
        "subject": headers.get("subject", ""),
        "label_ids": msg.get("labelIds", []),  # labels already on this message
        "plain": plain,
        "html": html,
    }
