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


def test_normalize_markdown_strips_inline_images():
    text = "Before ![alt](https://example.com/img.png) after"
    assert normalize_markdown(text) == "Before after"


def test_normalize_markdown_strips_linked_images():
    text = "[![tool](https://img.jpg)](https://dms.example.com/)"
    assert normalize_markdown(text) == ""


def test_normalize_markdown_drops_image_only_lines():
    text = "Team\n![CMO](https://example.com/cmo.png)\nNikolay"
    assert normalize_markdown(text) == "Team\nNikolay"


def test_normalize_markdown_drops_indented_image_line_under_bullet():
    text = "- **NVIDIA** – text.  \n  ![NVIDIA](https://nvidia.png)  "
    assert normalize_markdown(text) == "- **NVIDIA** – text."


def test_normalize_markdown_preserves_intentional_blank_lines():
    text = "Para one.\n\nPara two."
    assert normalize_markdown(text) == "Para one.\n\nPara two."
