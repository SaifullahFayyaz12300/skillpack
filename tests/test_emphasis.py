"""Tests for ``skillpack emphasis`` span checking (0.54.0)."""

import json
import os

import pytest

from skillpack import (EMPHASIS_KINDS, EmphasisReport, EmphasisSpan,
                       SkillpackError, build_emphasis,
                       check_emphasis, generate_completion,
                       render_emphasis, write_emphasis)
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


def test_all_marker_spellings():
    text = ("**bold** *italic* ***both*** __b2__ _i2_ ___both2___ "
            "~~gone~~\n")
    file = check_emphasis(text, source="a.md")
    assert [(s.marker, s.kind, s.text) for s in file.spans] == [
        ("**", "bold", "bold"), ("*", "italic", "italic"),
        ("***", "bold_italic", "both"), ("__", "bold", "b2"),
        ("_", "italic", "i2"), ("___", "bold_italic", "both2"),
        ("~~", "strikethrough", "gone"),
    ]
    assert all(isinstance(s, EmphasisSpan) for s in file.spans)
    assert file.spans[0].source == "a.md"
    assert file.spans[0].column == 1
    assert file.spans[0].words == 1
    assert not file.spans[0].empty
    assert file.issues == []
    assert EMPHASIS_KINDS == ("italic", "bold", "bold_italic",
                              "strikethrough")


def test_nested_emphasis():
    file = check_emphasis("**bold *italic* and _under_ bold**\n")
    assert [(s.kind, s.text) for s in file.spans] == [
        ("bold", "bold italic and under bold"),
        ("italic", "italic"), ("italic", "under"),
    ]
    assert file.issues == []


def test_adjacent_spans_are_not_empty():
    file = check_emphasis("**a** **b** and *c* *d*\n")
    assert [s.text for s in file.spans] == ["a", "b", "c", "d"]
    assert file.issues == []


def test_unbalanced_opener_and_closer():
    opener = check_emphasis("**never closed\n")
    assert opener.spans == []
    assert kinds(opener) == ["unbalanced_emphasis"]
    assert "never closes" in opener.issues[0].message
    closer = check_emphasis("stray word** here\n")
    assert closer.spans == []
    assert kinds(closer) == ["unbalanced_emphasis"]
    assert "closes nothing" in closer.issues[0].message


def test_unbalanced_italic_underscore_and_strikethrough():
    file = check_emphasis("*open\n\n_under\n\n~~gone\n")
    assert kinds(file) == ["unbalanced_emphasis"] * 3
    assert [i.line for i in file.issues] == [1, 3, 5]


def test_mismatched_markers_do_not_pair():
    file = check_emphasis("*italic_ and **bold__\n")
    assert file.spans == []
    assert kinds(file) == ["unbalanced_emphasis"] * 4


def test_empty_emphasis_spellings():
    file = check_emphasis(
        "a **** b ** ** c * * d ~~ ~~ e __ __ f _ _ g\n")
    assert [s.marker for s in file.spans] == [
        "**", "**", "*", "~~", "__", "_"]
    assert all(s.empty for s in file.spans)
    assert kinds(file) == ["empty_emphasis"] * 6


def test_empty_emphasis_at_line_edges():
    file = check_emphasis("** ** lead\n\ntail ****\n")
    assert kinds(file) == ["empty_emphasis"] * 2
    assert [i.line for i in file.issues] == [1, 3]


def test_span_crossing_blank_line():
    file = check_emphasis("**starts here\n\nends here** done\n")
    assert len(file.spans) == 1
    span = file.spans[0]
    assert (span.line, span.end_line) == (1, 3)
    assert kinds(file) == ["emphasis_spans_blank_line"]
    assert file.issues[0].line == 1


def test_soft_line_wrap_is_fine():
    file = check_emphasis("**starts here\nends here** done\n")
    assert len(file.spans) == 1
    assert file.spans[0].text == "starts here ends here"
    assert file.issues == []


def test_intraword_underscores_are_names():
    file = check_emphasis(
        "snake_case and a__b__c and some_file_name.md stay clean\n")
    assert file.spans == []
    assert file.issues == []


def test_template_fill_blanks_are_literal():
    file = check_emphasis(
        "Name: ______ Date: ___ Version v___\n"
        "- Target: <___> (planned: __ actual: __)\n"
        "- Budget: ___ spent of ___ total\n")
    assert file.spans == []
    assert file.issues == []


def test_multiplication_bullets_and_rules_are_literal():
    file = check_emphasis(
        "2 * 3 * 4 is arithmetic\n* a bullet item\n"
        "* another item\n\n***\n\n---\n")
    assert file.spans == []
    assert file.issues == []


def test_single_tilde_is_literal():
    file = check_emphasis("about ~5 minutes, ~roughly~\n")
    assert file.spans == []
    assert file.issues == []


def test_code_spans_and_fences_ignored():
    file = check_emphasis(
        "`**code**` and **real**\n\n```md\n* fenced *\n```\n\n"
        "~~real~~\n")
    assert [(s.kind, s.text) for s in file.spans] == [
        ("bold", "real"), ("strikethrough", "real")]
    assert file.issues == []


def test_escaped_markers_ignored():
    file = check_emphasis(
        r"\*not italic\* and \*\*not bold\*\* and \_under\_" + "\n")
    assert file.spans == []
    assert file.issues == []


def test_frontmatter_and_comments_ignored():
    text = ("---\nname: alpha\ndescription: **not emphasis**\n---\n\n"
            "<!-- **hidden** -->\nVisible **shown**.\n")
    file = check_emphasis(text)
    assert [s.text for s in file.spans] == ["shown"]
    assert file.issues == []


def test_emphasis_in_headings_lists_tables_and_quotes():
    text = ("# **Title**\n\n- item with *stress*\n"
            "| **cell** | plain |\n> quoted **words**\n")
    file = check_emphasis(text)
    assert [s.text for s in file.spans] == [
        "Title", "stress", "cell", "words"]
    assert file.issues == []


def test_link_text_emphasis_and_url_underscores():
    file = check_emphasis(
        "[**bold link**](https://example.com/some_path_here) "
        "and [plain](other_file.md)\n")
    assert [(s.kind, s.text) for s in file.spans] == [
        ("bold", "bold link")]
    assert file.issues == []


def test_space_inside_marker_does_not_open():
    file = check_emphasis("word ** not bold** here\n")
    assert file.spans == []
    assert kinds(file) == ["unbalanced_emphasis"]


def test_build_skill_library_and_file(tmp_path):
    make_skill(tmp_path, "alpha", body="**bold** words\n",
               files={"notes.md": "*italic* and **broken\n"})
    make_skill(tmp_path, "beta", body="plain prose\n")
    report = build_emphasis(tmp_path)
    assert isinstance(report, EmphasisReport)
    assert report.kind == "library"
    assert report.summary["files"] == 3
    assert report.summary["spans"] == 2
    assert report.summary["unbalanced"] == 1
    assert report.summary["files_without_emphasis"] == 1
    assert report.any_issues
    skill = build_emphasis(tmp_path / "alpha")
    assert skill.kind == "skill"
    assert [f.path for f in skill.files] == ["SKILL.md", "notes.md"]
    single = build_emphasis(tmp_path / "alpha" / "notes.md")
    assert single.kind == "file"
    assert single.files[0].path == "notes.md"
    assert single.spans[0].source == "notes.md"


def test_build_rejects_bad_paths(tmp_path):
    with pytest.raises(SkillpackError):
        build_emphasis(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("**bold**\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_emphasis(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_emphasis(empty)


def test_symlinks_never_followed_and_caches_excluded(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="**fine**\n")
    outside = tmp_path / "outside.md"
    outside.write_text("**outside**\n", encoding="utf-8")
    os.symlink(outside, skill / "linked.md")
    cache = skill / "__pycache__"
    cache.mkdir()
    (cache / "cached.md").write_text("**cached**\n",
                                     encoding="utf-8")
    report = build_emphasis(skill)
    assert [f.path for f in report.files] == ["SKILL.md"]
    assert report.summary["spans"] == 1
    with pytest.raises(SkillpackError):
        build_emphasis(skill / "linked.md")


def test_unreadable_file_is_error_not_failure(tmp_path):
    make_skill(tmp_path, "alpha", body="**fine**\n",
               files={"bad.md": b"\xff\xfe not utf-8 **x**"})
    report = build_emphasis(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["spans"] == 1
    bad = [f for f in report.files if f.path == "bad.md"][0]
    assert bad.error


def test_render_and_json_shape(tmp_path):
    make_skill(tmp_path, "alpha",
               body="**bold** and *italic*\n\nempty ** ** here\n",
               files={"plain.md": "No emphasis here.\n"})
    report = build_emphasis(tmp_path / "alpha")
    text = render_emphasis(report)
    assert "3 span(s)" in text.splitlines()[0]
    assert "2 bold" in text.splitlines()[0]
    assert "1 empty" in text.splitlines()[0]
    assert "[bold]" in text
    assert "[empty]" in text
    assert "(no emphasis)" in text
    data = report.to_dict()
    assert data["kind"] == "skill"
    assert data["summary"]["spans"] == 3
    assert data["summary"]["files_without_emphasis"] == 1
    file = data["files"][0]
    assert file["spans"][0] == {
        "source": "SKILL.md", "line": 8, "end_line": 8,
        "column": 1, "marker": "**", "kind": "bold",
        "text": "bold", "words": 1, "empty": False}
    assert {i["kind"] for i in file["issues"]} == {"empty_emphasis"}
    json.dumps(data)  # serialisable


def test_write_atomic_refusals_and_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="**fine**\n")
    report = build_emphasis(skill)
    out = tmp_path / "deep" / "emphasis.txt"
    assert write_emphasis(report, out) == out
    assert "1 span(s)" in out.read_text(encoding="utf-8")
    out.chmod(0o640)
    write_emphasis(report, out, as_json=True)
    assert json.loads(out.read_text(encoding="utf-8"))["kind"] \
        == "skill"
    assert out.stat().st_mode & 0o777 == 0o640
    with pytest.raises(SkillpackError):
        write_emphasis(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    os.symlink(out, link)
    with pytest.raises(SkillpackError):
        write_emphasis(report, link)


def test_cli_text_json_strict_and_output(tmp_path, capsys):
    skill = make_skill(tmp_path, "alpha", body="**broken\n")
    assert main(["emphasis", str(skill)]) == 0
    out = capsys.readouterr().out
    assert "1 issue(s)" in out
    assert main(["emphasis", str(skill), "--strict"]) == 1
    capsys.readouterr()
    assert main(["emphasis", str(skill), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["unbalanced"] == 1
    dest = tmp_path / "report.txt"
    assert main(["emphasis", str(skill), "-o", str(dest)]) == 0
    assert "emphasis: 0 span(s)" in capsys.readouterr().out
    assert dest.exists()
    assert main(["emphasis", str(tmp_path / "missing")]) == 1


def test_cli_clean_skill_passes_strict(tmp_path, capsys):
    skill = make_skill(
        tmp_path, "alpha",
        body="**bold** and snake_case and 2 * 3\n")
    assert main(["emphasis", str(skill), "--strict"]) == 0
    assert "(no emphasis)" not in capsys.readouterr().out


def test_completion_includes_emphasis():
    for shell in ("bash", "zsh", "fish"):
        assert "emphasis" in generate_completion(shell)
