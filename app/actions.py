"""Week 7: decide what to do with an email once the AI has given a category and a confidence.

All decisions are made here, in one small pure function, so they are easy to test and to explain.

Rules, in order:
  1. Confidence below the threshold -> only the review label (AI/Review). No star, no archive.
  2. Starring is OFF by default. When on, only categories in STAR_CATEGORIES are starred.
  3. Archiving is OFF by default. When on, an email is archived only if
       - its category is in ARCHIVE_CATEGORIES, and
       - its category is NOT in NEVER_ARCHIVE (hard-coded below, cannot be configured away), and
       - its confidence is at least ARCHIVE_MIN_CONFIDENCE (stricter than the label threshold).
     "Archive" means removing the INBOX label. The email is never deleted and stays searchable.
"""
from dataclasses import dataclass

REVIEW_CATEGORY = "Review"  # becomes the Gmail label AI/Review

# The guide's rule: important mail is never archived. Written here in code, not in .env, so a
# typo in a settings file cannot make the system hide an urgent, money or meeting email.
# Bills and Security are added because a missed bill or security alert is just as harmful.
NEVER_ARCHIVE = frozenset({"Urgent", "Finance", "Meetings", "Bills", "Security"})


@dataclass(frozen=True)
class Plan:
    label_category: str   # which AI/<name> label to apply
    status: str           # "labelled" or "needs_review"
    action: str           # text stored in email_log.action_taken
    star: bool
    archive: bool


def plan_actions(category, confidence, *, threshold, enable_star, enable_archive,
                 star_categories, archive_categories, archive_min_confidence):
    if confidence is None or confidence < threshold:
        return Plan(REVIEW_CATEGORY, "needs_review", "review_label_applied", False, False)

    star = bool(enable_star and category in star_categories)
    archive = bool(
        enable_archive
        and category in archive_categories
        and category not in NEVER_ARCHIVE
        and confidence >= max(threshold, archive_min_confidence)
    )
    action = "label_applied"
    if star:
        action += "+starred"
    if archive:
        action += "+archived"
    return Plan(category, "labelled", action, star, archive)
