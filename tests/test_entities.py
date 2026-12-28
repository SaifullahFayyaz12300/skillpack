"""Tests for ``skillpack entities`` entity checking (0.56.0)."""

import json
import os

import pytest

from skillpack import (ENTITY_KINDS, EntitiesReport, Entity,
                       SkillpackError, build_entities,
                       check_entities, generate_completion,
                       render_entities, write_entities)
from skillpack.cli import main


def make_skill(root, name="alpha", body="", files=None):
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: A test skill. Use when testing.\n"
        f"---\n\n# {name}\n\n{body}", encoding="utf-8")
    for rel, content in (files or {}).items():
        target = d / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return d


def kinds(file):
    return [issue.kind for issue in file.issues]


def test_named_numeric_and_hex_entities():
    file = check_entities(
        "Tom &amp; Jerry &mdash; &#169; &#x2014; &#X41;\n",
        source="a.md")
    assert [(e.text, e.kind, e.decoded) for e in file.entities] == [
        ("&amp;", "named", "&"),
        ("&mdash;", "named", "—"),
        ("&#169;", "numeric", "©"),
        ("&#x2014;", "hex", "—"),
        ("&#X41;", "hex", "A"),
    ]
    assert all(isinstance(e, Entity) for e in file.entities)
    assert all(e.valid for e in file.entities)
    assert file.entities[0].source == "a.md"
    assert file.entities[0].column == 5
    assert file.entities[0].name == "amp"
    assert file.entities[2].name == "#169"
    assert file.entities[2].codepoint == 169
    assert file.issues == []
    assert ENTITY_KINDS == ("named", "numeric", "hex")


def test_long_and_digit_named_entities():
    file = check_entities("&CounterClockwiseContourIntegral; "
                          "&frac12; &sup2; &notin;\n")
    assert [e.decoded for e in file.entities] == ["∳", "½", "²", "∉"]
    assert file.issues == []


def test_unknown_named_entity():
    file = check_entities("a &foo; b &notit; c\n")
    assert [e.valid for e in file.entities] == [False, False]
    assert [e.decoded for e in file.entities] == [None, None]
    assert kinds(file) == ["unknown_named_entity",
                           "unknown_named_entity"]
    assert file.issues[0].line == 1
    assert "not an HTML entity" in file.issues[0].message


def test_unknown_named_entity_hints():
    file = check_entities("&Amp; and &ampp; and &mdahs;\n")
    assert kinds(file) == ["unknown_named_entity"] * 3
    assert "did you mean '&amp;'" in file.issues[0].message
    assert "did you mean '&amp;'" in file.issues[1].message
    assert "did you mean '&mdash;'" in file.issues[2].message


def test_malformed_numeric_and_hex():
    file = check_entities(
        "&#; &#x; &#xZZ; &#12a; &#x1G; &#-5;\n")
    assert len(file.entities) == 6
    assert not any(e.valid for e in file.entities)
    assert kinds(file) == ["malformed_entity"] * 6


def test_malformed_missing_hash_and_empty():
    file = check_entities("&123; and &; here\n")
    assert [(e.text, e.kind) for e in file.entities] == [
        ("&123;", "numeric"), ("&;", "named")]
    assert kinds(file) == ["malformed_entity", "malformed_entity"]
    assert "missing its '#'" in file.issues[0].message
    assert "empty entity" in file.issues[1].message


def test_out_of_range_code_points():
    file = check_entities(
        "&#0; &#xD800; &#x110000; &#99999999; &#7; &#x7F; "
        "&#xFFFE; &#xFDD0;\n")
    assert kinds(file) == ["malformed_entity"] * 8
    assert "zero" in file.issues[0].message
    assert "surrogate" in file.issues[1].message
    assert "past the last code point" in file.issues[2].message
    assert "control character" in file.issues[4].message


def test_huge_code_point_does_not_crash():
    file = check_entities("&#" + "9" * 5000 + "; &#x" + "F" * 5000
                          + ";\n")
    assert kinds(file) == ["malformed_entity", "malformed_entity"]


def test_valid_code_point_edges():
    file = check_entities("&#9; &#10; &#000169; &#128; "
                          "&#x10FFFD; &#x1F600;\n")
    assert [e.decoded for e in file.entities] == [
        "\t", "\n", "©", "€", "\U0010fffd", "\U0001f600"]
    assert file.issues == []


def test_missing_semicolon_named():
    file = check_entities("&copy 2026, &mdash done, &amp more\n")
    assert [(e.text, e.decoded, e.valid) for e in file.entities] == [
        ("&copy", "©", False),
        ("&mdash", "—", False),
        ("&amp", "&", False),
    ]
    assert kinds(file) == ["missing_semicolon"] * 3
    assert "write '&copy;'" in file.issues[0].message


def test_missing_semicolon_before_digits():
    file = check_entities("&copy2026 and &reg2026\n")
    assert [e.text for e in file.entities] == ["&copy", "&reg"]
    assert kinds(file) == ["missing_semicolon", "missing_semicolon"]


def test_missing_semicolon_numeric_and_hex():
    file = check_entities("&#169 and &#xA9 and &#169a end\n")
    assert [(e.text, e.kind, e.decoded) for e in file.entities] == [
        ("&#169", "numeric", "©"),
        ("&#xA9", "hex", "©"),
        ("&#169", "numeric", "©"),
    ]
    assert kinds(file) == ["missing_semicolon"] * 3


def test_missing_semicolon_at_end_of_line_and_file():
    file = check_entities("one &copy\ntwo &#169")
    assert [e.line for e in file.entities] == [1, 2]
    assert kinds(file) == ["missing_semicolon", "missing_semicolon"]


def test_bare_ampersands():
    file = check_entities(
        "Tom & Jerry, fish &chips, salt &\npepper &.\n")
    assert file.entities == []
    assert kinds(file) == ["bare_ampersand"] * 4
    assert [issue.line for issue in file.issues] == [1, 1, 1, 2]


def test_abbreviations_and_operators_are_clean():
    file = check_entities(
        "M&E track, R&D, AT&T, &D dept, a && b, x &= y\n")
    assert file.entities == []
    assert file.issues == []


def test_query_strings_are_clean():
    file = check_entities(
        "see ?a=1&b=2 and ?x=1&copy=2 in prose\n")
    assert file.entities == []
    assert file.issues == []


def test_urls_are_skipped_but_titles_checked():
    file = check_entities(
        "[x](https://e.com/?a=1&copy=2 \"Tom &amp; Jerry\") "
        "https://e.com/?a=1&b=2 <https://e.com/?x=1&y=2> "
        "www.e.com/?a=1&b=2\n")
    assert [e.text for e in file.entities] == ["&amp;"]
    assert file.issues == []


def test_reference_definition_url_skipped_text_checked():
    file = check_entities(
        "[x][r] and &amp;\n\n"
        "[r]: https://e.com/?a=1&copy=2 \"Tom & Jerry\"\n"
        "[^1]: footnote &copy text\n")
    assert [e.text for e in file.entities] == ["&amp;", "&copy"]
    assert kinds(file) == ["bare_ampersand", "missing_semicolon"]


def test_html_attributes():
    file = check_entities(
        '<a href="?a=1&b=2" title="Tom &amp; Jerry">x</a> '
        '<span title="Tom & Jerry">y</span>\n')
    assert [e.text for e in file.entities] == ["&amp;"]
    assert kinds(file) == ["bare_ampersand"]


def test_fenced_code_and_frontmatter_skipped():
    text = ("---\nname: x\ndescription: has &foo;\n---\n\n"
            "```bash\necho &foo; &\n```\n\nplain &amp; text.\n")
    file = check_entities(text)
    assert [e.text for e in file.entities] == ["&amp;"]
    assert file.issues == []


def test_tilde_fence_skipped():
    file = check_entities("~~~\n&foo;\n~~~\n\n&amp;\n")
    assert [e.text for e in file.entities] == ["&amp;"]
    assert file.issues == []


def test_inline_code_skipped():
    file = check_entities(
        "write `&foo;` or ``&copy`` not &amp;\n")
    assert [e.text for e in file.entities] == ["&amp;"]
    assert file.issues == []


def test_html_comment_skipped():
    file = check_entities(
        "<!-- &foo; & --> text &amp; <!-- unclosed &foo;\n")
    assert [e.text for e in file.entities] == ["&amp;"]
    assert file.issues == []


def test_comment_shown_as_code_is_text():
    file = check_entities(
        "the `<!-- &foo; -->` marker, and &amp; done.\n")
    assert [e.text for e in file.entities] == ["&amp;"]
    assert file.issues == []


def test_escaped_ampersand_is_literal():
    file = check_entities("a \\&foo; b \\&amp; c &amp;\n")
    assert [e.text for e in file.entities] == ["&amp;"]
    assert file.issues == []


def test_double_backslash_entity_counts():
    file = check_entities("a \\\\&amp; b\n")
    assert [e.text for e in file.entities] == ["&amp;"]
    assert file.issues == []


def test_no_entities_no_issues():
    file = check_entities("plain prose, nothing special.\n")
    assert file.entities == []
    assert file.issues == []


def test_build_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha", body="Tom &amp; Jerry\n")
    make_skill(tmp_path, "beta", body="broken &foo; and &\n")
    report = build_entities(tmp_path)
    assert isinstance(report, EntitiesReport)
    assert report.kind == "library"
    assert report.summary["files"] == 2
    assert report.summary["entities"] == 2
    assert report.summary["named"] == 2
    assert report.summary["valid"] == 1
    assert report.summary["unknown"] == 1
    assert report.summary["bare_ampersands"] == 1
    assert report.summary["files_with_issues"] == 1
    assert report.any_issues
    one = build_entities(tmp_path / "alpha")
    assert one.kind == "skill"
    assert not one.any_issues


def test_build_single_file(tmp_path):
    doc = tmp_path / "notes.md"
    doc.write_text("&amp; and &#169;\n", encoding="utf-8")
    report = build_entities(doc)
    assert report.kind == "file"
    assert report.summary["entities"] == 2
    assert report.summary["numeric"] == 1
    assert report.files[0].path == "notes.md"


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError):
        build_entities(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("&amp;\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_entities(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_entities(empty)


def test_symlinked_path_refused(tmp_path):
    make_skill(tmp_path, "alpha", body="&amp;\n")
    link = tmp_path / "link"
    try:
        link.symlink_to(tmp_path / "alpha", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        build_entities(link)


def test_symlinked_file_inside_skill_skipped(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="&amp;\n")
    outside = tmp_path / "outside.md"
    outside.write_text("&foo;\n", encoding="utf-8")
    try:
        (skill / "linked.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    report = build_entities(skill)
    assert report.summary["files"] == 1
    assert report.summary["entities"] == 1
    assert not report.any_issues


def test_unreadable_file_is_error_not_fatal(tmp_path):
    make_skill(tmp_path, "alpha", body="&amp;\n",
               files={"bad.md": b"\xff\xfe &amp;"})
    report = build_entities(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["entities"] == 1


def test_render_and_json_shape(tmp_path):
    make_skill(tmp_path, "alpha", body="&amp; and &foo;\n")
    report = build_entities(tmp_path / "alpha")
    text = render_entities(report)
    assert "2 named" in text
    assert "[invalid]" in text
    assert "[unknown]" in text
    data = report.to_dict()
    assert set(data) == {"path", "kind", "summary", "files"}
    entity = data["files"][0]["entities"][0]
    assert entity["text"] == "&amp;"
    assert entity["decoded"] == "&"
    assert entity["codepoint"] == 38
    assert entity["valid"] is True
    assert json.dumps(data)


def test_write_atomic_and_refusals(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="&amp;\n")
    report = build_entities(skill)
    out = tmp_path / "deep" / "report.txt"
    assert write_entities(report, out) == out
    assert "1 entities" in out.read_text(encoding="utf-8")
    out_json = tmp_path / "report.json"
    write_entities(report, out_json, as_json=True)
    assert json.loads(out_json.read_text(encoding="utf-8"))[
        "summary"]["entities"] == 1
    with pytest.raises(SkillpackError):
        write_entities(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(out)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        write_entities(report, link)


def test_write_keeps_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="&amp;\n")
    out = tmp_path / "report.txt"
    out.write_text("old\n", encoding="utf-8")
    os.chmod(out, 0o640)
    write_entities(build_entities(skill), out)
    assert oct(out.stat().st_mode & 0o777) == "0o640"


def test_cli_exit_codes(tmp_path, capsys):
    make_skill(tmp_path, "alpha", body="&amp;\n")
    make_skill(tmp_path, "beta", body="broken &foo;\n")
    assert main(["entities", str(tmp_path / "alpha")]) == 0
    assert "1 entities" in capsys.readouterr().out
    assert main(["entities", str(tmp_path / "beta")]) == 0
    capsys.readouterr()
    assert main(["entities", str(tmp_path / "beta"),
                 "--strict"]) == 1
    capsys.readouterr()
    assert main(["entities", str(tmp_path / "alpha"),
                 "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["entities"] == 1
    out = tmp_path / "out.txt"
    assert main(["entities", str(tmp_path / "alpha"),
                 "-o", str(out)]) == 0
    assert "->" in capsys.readouterr().out
    assert out.is_file()


def test_completion_includes_command():
    from skillpack.cli import build_parser
    for shell in ("bash", "zsh", "fish"):
        assert "entities" in generate_completion(
            shell, build_parser())
