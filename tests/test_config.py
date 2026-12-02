import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.mark.parametrize("field", ["confidence_threshold", "archive_min_confidence"])
@pytest.mark.parametrize("value", [1.5, -0.1])
def test_confidence_settings_must_be_between_0_and_1(field, value):
    with pytest.raises(ValidationError):
        Settings(**{field: value})


def test_category_lists_are_parsed():
    s = Settings(archive_categories=" Promotions , Newsletters ,, ", star_categories="Urgent")
    assert s.archive_set == {"Promotions", "Newsletters"} and s.star_set == {"Urgent"}


def test_risky_actions_are_off_by_default():
    s = Settings()
    assert s.enable_star is False and s.enable_archive is False
