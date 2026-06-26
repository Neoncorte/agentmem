from agentmem.pipeline.normalize import normalize_markdown


def test_normalize_markdown_collapses_horizontal_whitespace():
    text = "Hello   world\t\there"
    assert normalize_markdown(text) == "Hello world here"


def test_normalize_markdown_preserves_newlines_and_headings():
    text = "# Title  \n\nParagraph   one.\n## Sub  "
    assert normalize_markdown(text) == "# Title\n\nParagraph one.\n## Sub"


def test_normalize_markdown_normalizes_unicode_and_line_endings():
    text = "Caf\u00e9\r\nline"
    assert normalize_markdown(text) == "Café\nline"
