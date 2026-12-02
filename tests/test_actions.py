import pytest

from app.actions import NEVER_ARCHIVE, REVIEW_CATEGORY, plan_actions

KW = dict(threshold=0.70, enable_star=False, enable_archive=False, star_categories={"Urgent"},
          archive_categories={"Promotions", "Newsletters"}, archive_min_confidence=0.90)
ON = {**KW, "enable_star": True, "enable_archive": True}


def test_defaults_label_only_even_at_full_confidence():
    p = plan_actions("Promotions", 0.99, **KW)
    assert (p.label_category, p.status, p.star, p.archive, p.action) == (
        "Promotions", "labelled", False, False, "label_applied")


def test_below_threshold_goes_to_review_at_threshold_is_normal():
    low = plan_actions("Finance", 0.69, **KW)
    assert (low.label_category, low.status, low.action) == (REVIEW_CATEGORY, "needs_review", "review_label_applied")
    assert plan_actions("Finance", 0.70, **KW).status == "labelled"


def test_missing_confidence_goes_to_review():
    assert plan_actions("Finance", None, **KW).status == "needs_review"


def test_archive_needs_allowed_category_and_high_confidence():
    assert plan_actions("Promotions", 0.95, **ON).action == "label_applied+archived"
    assert not plan_actions("Promotions", 0.85, **ON).archive          # below ARCHIVE_MIN_CONFIDENCE
    assert not plan_actions("Personal", 0.99, **ON).archive            # category not listed


def test_star_only_for_listed_categories():
    p = plan_actions("Urgent", 0.95, **ON)
    assert p.star and p.action == "label_applied+starred"
    assert not plan_actions("Promotions", 0.95, **ON).star


@pytest.mark.parametrize("category", sorted(NEVER_ARCHIVE))
def test_never_archive_categories_stay_in_the_inbox_even_if_misconfigured(category):
    bad = {**ON, "archive_categories": set(NEVER_ARCHIVE)}
    assert not plan_actions(category, 1.0, **bad).archive


def test_the_guides_three_protected_categories_are_included():
    assert {"Urgent", "Finance", "Meetings"} <= NEVER_ARCHIVE


def test_low_confidence_is_never_starred_or_archived():
    p = plan_actions("Promotions", 0.5, **ON)
    assert not p.star and not p.archive


def test_star_and_archive_can_combine():
    p = plan_actions("Newsletters", 0.99, **{**ON, "star_categories": {"Newsletters"}})
    assert p.action == "label_applied+starred+archived"
