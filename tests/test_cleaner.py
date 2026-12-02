from app.cleaner import MAX_CHARS, clean_email, html_to_text


def test_plain_text_is_preferred_over_html():
    assert clean_email("plain words", "<p>html words</p>") == "plain words"


def test_html_is_used_when_there_is_no_plain_text():
    assert clean_email("   ", "<p>Hello</p><p>World</p>") == "Hello\nWorld"


def test_html_to_text_drops_scripts_styles_and_head():
    html = "<html><head><title>T</title></head><style>p{}</style><script>evil()</script><p>Body</p></html>"
    text = html_to_text(html)
    assert "Body" in text and "evil" not in text and "p{}" not in text and "T" not in text.replace("Body", "")


def test_empty_input_gives_empty_text():
    assert clean_email("", "") == ""


def test_quoted_reply_lines_are_removed():
    assert clean_email("New text\n> old quoted line\n> another", "") == "New text"


def test_signature_after_double_dash_is_cut():
    assert clean_email("Thanks\n--\nJohn Smith\nCEO", "") == "Thanks"


def test_quoted_thread_after_on_wrote_is_cut():
    assert clean_email("Reply here\nOn Mon, 1 Jan 2026, Bob wrote:\nold stuff", "") == "Reply here"


def test_unsubscribe_footer_lines_are_removed():
    assert clean_email("Sale today\nClick to Unsubscribe here", "") == "Sale today"


def test_urls_become_link_placeholders():
    assert clean_email("Visit https://example.com/a?b=1&c=2 now", "") == "Visit [link] now"


def test_whitespace_and_blank_lines_are_collapsed():
    assert clean_email("a   b\t\tc\n\n\n\n\nd", "") == "a b c\n\nd"


def test_output_is_truncated():
    assert len(clean_email("x" * 5000, "")) == MAX_CHARS
    assert len(clean_email("x" * 5000, "", max_chars=10)) == 10
