from app.categories import CATEGORIES


def test_sixteen_categories_with_a_catch_all():
    assert len(CATEGORIES) == 16
    assert "Other" in CATEGORIES


def test_every_category_has_a_real_definition():
    for name, desc in CATEGORIES.items():
        assert name.strip() == name and name
        assert len(desc) > 10, name


def test_category_names_work_as_gmail_labels():
    for name in CATEGORIES:
        assert "/" not in name and "," not in name
