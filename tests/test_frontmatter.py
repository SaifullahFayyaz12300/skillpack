import pytest

from skillpack.frontmatter import FrontmatterError, parse_frontmatter


def test_parse_valid_frontmatter():
    text = "---\nname: demo\ndescription: A demo skill for tests.\n---\n\n# Demo\n\nBody.\n"
    fields, body = parse_frontmatter(text)
    assert fields == {"name": "demo", "description": "A demo skill for tests."}
    assert body.startswith("# Demo")


def test_parse_quoted_values_and_comments():
    text = '---\n# a comment\nname: "demo"\ndescription: \'Quoted description here.\'\n---\nBody\n'
    fields, _ = parse_frontmatter(text)
    assert fields["name"] == "demo"
    assert fields["description"] == "Quoted description here."


def test_value_may_contain_colons():
    text = "---\nname: demo\ndescription: Use it: when needed, always.\n---\nBody\n"
    fields, _ = parse_frontmatter(text)
    assert fields["description"] == "Use it: when needed, always."


def test_missing_frontmatter_raises():
    with pytest.raises(FrontmatterError, match="does not start"):
        parse_frontmatter("# Just a heading\n")


def test_unclosed_frontmatter_raises():
    with pytest.raises(FrontmatterError, match="never closed"):
        parse_frontmatter("---\nname: demo\n")


def test_malformed_line_raises():
    with pytest.raises(FrontmatterError, match="malformed"):
        parse_frontmatter("---\nname demo\n---\nBody\n")


def test_duplicate_key_raises():
    with pytest.raises(FrontmatterError, match="duplicate"):
        parse_frontmatter("---\nname: a\nname: b\n---\nBody\n")
