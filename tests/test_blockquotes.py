"""Tests for ``skillpack blockquotes`` quote checking (0.53.0)."""

import json
import os

import pytest

from skillpack import (ALERT_TYPES, Blockquote, BlockquoteIssue,
                       BlockquotesReport, SkillpackError,
                       build_blockquotes, check_blockquotes,
                       generate_completion, render_blockquotes,
                       write_blockquotes)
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


def test_simple_and_multi_paragraph_quotes():
    text = ("> **Bold** words\n> [link](x.md) more\n>\n"
            "> second paragraph\n\nProse.\n\n> another quote\n")
    file = check_blockquotes(text, source="a.md")
    assert [(q.start_line, q.end_line, q.depth, q.quoted_lines,
             q.text) for q in file.blockquotes] == [
        (1, 4, 1, 4, "Bold words link more second paragraph"),
        (8, 8, 1, 1, "another quote"),
    ]
    assert all(isinstance(q, Blockquote) for q in file.blockquotes)
    assert file.blockquotes[0].source == "a.md"
    assert file.blockquotes[0].words == 6
    assert file.blockquotes[0].alert is None
    assert file.issues == []


def test_nested_quotes_compact_and_spaced():
    text = "> outer\n> > nested\n>> also nested\n> back out\n"
    file = check_blockquotes(text)
    assert len(file.blockquotes) == 1
    quote = file.blockquotes[0]
    assert quote.depth == 2
    assert quote.quoted_lines == 4
    assert quote.text == "outer nested also nested back out"
    assert file.issues == []


def test_lazy_continuation_belongs_to_quote():
    text = "> quoted line\nlazy continuation\n\nOutside.\n"
    file = check_blockquotes(text)
    assert len(file.blockquotes) == 1
    quote = file.blockquotes[0]
    assert (quote.start_line, quote.end_line) == (1, 2)
    assert quote.quoted_lines == 1
    assert quote.text == "quoted line lazy continuation"
    assert file.issues == []


def test_heading_list_and_blank_end_quote():
    text = ("> quote\n# Heading\n\n> quote two\n- list item\n\n"
            "> quote three\n\n> quote four\n")
    file = check_blockquotes(text)
    assert [q.text for q in file.blockquotes] == [
        "quote", "quote two", "quote three", "quote four"]
    assert file.issues == []


def test_empty_blockquotes():
    text = ">\n\n> >\n\n> [!NOTE]\n\n> full\n"
    file = check_blockquotes(text)
    assert [q.empty for q in file.blockquotes] == [
        True, True, True, False]
    # The nested-only quote also starts past the outer level.
    assert kinds(file) == ["empty_blockquote", "depth_jump",
                           "empty_blockquote", "empty_blockquote"]
    assert [issue.line for issue in file.issues] == [1, 3, 3, 5]


def test_depth_jumps():
    text = "> outer\n>>> too deep\n> back\n>> nested\n"
    file = check_blockquotes(text)
    assert kinds(file) == ["depth_jump"]
    assert file.issues[0].line == 2
    assert isinstance(file.issues[0], BlockquoteIssue)
    assert "jumps from 1 to 3" in file.issues[0].message
    # Coming back up any number of levels is fine.
    assert file.blockquotes[0].depth == 3


def test_quote_starting_nested_is_depth_jump():
    file = check_blockquotes(">> starts deep\n>> still deep\n")
    assert kinds(file) == ["depth_jump"]
    assert "starts at depth 2" in file.issues[0].message


def test_missing_space():
    text = ">no space\n> >also none\n>> compact is fine\n> fine\n"
    file = check_blockquotes(text)
    assert kinds(file) == ["missing_space", "missing_space"]
    assert [issue.line for issue in file.issues] == [1, 2]
    assert "runs into its text" in file.issues[0].message
    assert file.blockquotes[0].text == (
        "no space also none compact is fine fine")


def test_valid_alerts():
    for alert in ALERT_TYPES:
        file = check_blockquotes(
            f"> [!{alert}]\n> Body text.\n")
        assert file.blockquotes[0].alert == alert
        assert file.blockquotes[0].text == "Body text."
        assert file.issues == []


def test_unknown_alerts():
    text = "> [!FOO]\n> body\n\n> [!note]\n> body\n"
    file = check_blockquotes(text)
    assert kinds(file) == ["unknown_alert", "unknown_alert"]
    assert "[!FOO]' is not a GitHub alert" in file.issues[0].message
    assert "write '[!NOTE]'" in file.issues[1].message
    assert [q.alert for q in file.blockquotes] == [None, None]


def test_misplaced_alerts():
    text = ("> intro first\n> [!NOTE]\n> body\n\n"
            "> [!TIP] with extra text\n> body\n\n"
            "> outer\n> > [!WARNING]\n> body\n\n"
            ">\n> [!CAUTION]\n> body\n")
    file = check_blockquotes(text)
    assert kinds(file) == ["misplaced_alert"] * 4
    assert [issue.line for issue in file.issues] == [2, 5, 9, 13]
    assert all(q.alert is None for q in file.blockquotes)


def test_alert_marker_mid_text_is_plain_text():
    file = check_blockquotes("> See [!NOTE] inline here.\n")
    assert file.issues == []
    assert file.blockquotes[0].alert is None


def test_not_quotes():
    text = ("a > b comparison\n\n    > indented code\n\n"
            "email > quoted in prose\n")
    file = check_blockquotes(text)
    assert file.blockquotes == []
    assert file.issues == []


def test_code_frontmatter_and_comments_skipped():
    text = ("---\nname: x\ndescription: > folded\n---\n\n"
            "> real\n\n```\n> fenced\n```\n\n"
            "~~~\n> tilde fenced\n~~~\n\n"
            "<!-- > comment -->\n<!-- multi\n> comment\n-->\n\n"
            "> also real\n")
    file = check_blockquotes(text)
    assert [q.text for q in file.blockquotes] == [
        "real", "also real"]
    assert file.issues == []


def test_no_blockquotes():
    file = check_blockquotes("Just a paragraph.\n\n# Heading\n")
    assert file.blockquotes == []
    assert file.issues == []


def test_build_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha",
               body="> [!NOTE]\n> noted\n\n>no space\n\n>\n",
               files={"guide.md": "> outer\n>>> jump\n"})
    make_skill(tmp_path, "beta", body="> fine\n")
    report = build_blockquotes(tmp_path)
    assert isinstance(report, BlockquotesReport)
    assert report.kind == "library"
    summary = report.summary
    assert summary["files"] == 3
    assert summary["blockquotes"] == 5
    assert summary["quoted_lines"] == 7
    assert summary["nested"] == 1
    assert summary["alerts"] == 1
    assert summary["empty"] == 1
    assert summary["depth_jumps"] == 1
    assert summary["missing_spaces"] == 1
    assert summary["unknown_alerts"] == 0
    assert summary["misplaced_alerts"] == 0
    assert summary["files_with_issues"] == 2
    assert summary["issues"] == 3
    assert summary["errors"] == 0
    assert report.any_issues
    beta = [f for f in report.files if f.path == "beta/SKILL.md"][0]
    assert beta.issues == []

    single = build_blockquotes(tmp_path / "alpha")
    assert single.kind == "skill"
    assert single.summary["files"] == 2


def test_build_single_file(tmp_path):
    doc = tmp_path / "doc.markdown"
    doc.write_text("> quoted\n", encoding="utf-8")
    report = build_blockquotes(doc)
    assert report.kind == "file"
    assert report.files[0].path == "doc.markdown"
    assert report.summary["blockquotes"] == 1
    assert report.summary["issues"] == 0


def test_build_errors(tmp_path):
    with pytest.raises(SkillpackError):
        build_blockquotes(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("hi", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_blockquotes(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_blockquotes(empty)


def test_symlinks_never_followed_and_caches_excluded(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="> fine\n")
    outside = tmp_path / "outside.md"
    outside.write_text("> outside\n", encoding="utf-8")
    os.symlink(outside, skill / "linked.md")
    cache = skill / "__pycache__"
    cache.mkdir()
    (cache / "cached.md").write_text("> cached\n", encoding="utf-8")
    report = build_blockquotes(skill)
    assert [f.path for f in report.files] == ["SKILL.md"]
    assert report.summary["blockquotes"] == 1
    with pytest.raises(SkillpackError):
        build_blockquotes(skill / "linked.md")


def test_unreadable_file_is_error_not_failure(tmp_path):
    make_skill(tmp_path, "alpha", body="> fine\n",
               files={"bad.md": b"\xff\xfe not utf-8 > x"})
    report = build_blockquotes(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["blockquotes"] == 1
    bad = [f for f in report.files if f.path == "bad.md"][0]
    assert bad.error


def test_render_and_json_shape(tmp_path):
    make_skill(tmp_path, "alpha",
               body="> [!NOTE]\n> noted\n\n>no space\n\n>\n",
               files={"plain.md": "No quotes here.\n"})
    report = build_blockquotes(tmp_path / "alpha")
    text = render_blockquotes(report)
    assert "1 alert(s)" in text.splitlines()[0]
    assert "1 empty" in text.splitlines()[0]
    assert "2 issue(s)" in text.splitlines()[0]
    assert "[alert: NOTE]" in text
    assert "[missing space]" in text
    assert "[empty]" in text
    assert "(no blockquotes)" in text
    data = report.to_dict()
    assert data["kind"] == "skill"
    assert data["summary"]["blockquotes"] == 3
    assert data["summary"]["files_without_blockquotes"] == 1
    file = data["files"][0]
    assert file["blockquotes"][0] == {
        "source": "SKILL.md", "start_line": 8, "end_line": 9,
        "depth": 1, "quoted_lines": 2, "text": "noted",
        "words": 1, "empty": False, "alert": "NOTE"}
    assert {i["kind"] for i in file["issues"]} == {
        "missing_space", "empty_blockquote"}
    json.dumps(data)  # serialisable


def test_write_atomic_refusals_and_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="> fine\n")
    report = build_blockquotes(skill)
    out = tmp_path / "deep" / "blockquotes.txt"
    assert write_blockquotes(report, out) == out
    assert "1 blockquote(s)" in out.read_text(encoding="utf-8")
    out.chmod(0o640)
    write_blockquotes(report, out, as_json=True)
    assert json.loads(out.read_text(encoding="utf-8"))["kind"] \
        == "skill"
    assert out.stat().st_mode & 0o777 == 0o640
    with pytest.raises(SkillpackError):
        write_blockquotes(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    os.symlink(out, link)
    with pytest.raises(SkillpackError):
        write_blockquotes(report, link)


def test_cli_text_json_strict_and_output(tmp_path, capsys):
    skill = make_skill(tmp_path, "alpha", body=">no space\n")
    assert main(["blockquotes", str(skill)]) == 0
    out = capsys.readouterr().out
    assert "1 issue(s)" in out
    assert main(["blockquotes", str(skill), "--strict"]) == 1
    capsys.readouterr()
    assert main(["blockquotes", str(skill), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["missing_spaces"] == 1
    dest = tmp_path / "report.txt"
    assert main(["blockquotes", str(skill), "-o", str(dest)]) == 0
    assert "blockquotes: 1 blockquote(s)" in capsys.readouterr().out
    assert dest.exists()
    assert main(["blockquotes", str(tmp_path / "missing")]) == 1


def test_cli_clean_skill_passes_strict(tmp_path, capsys):
    skill = make_skill(tmp_path, "alpha",
                       body="> [!TIP]\n> fine\n\n> > nested\n")
    # The nested quote starts a new block past the outer level,
    # so use a sound nested quote for the clean pass.
    assert main(["blockquotes", str(skill), "--strict"]) == 1
    capsys.readouterr()
    clean = make_skill(tmp_path, "beta",
                       body="> [!TIP]\n> fine\n> > nested\n")
    assert main(["blockquotes", str(clean), "--strict"]) == 0
    assert "(no blockquotes)" not in capsys.readouterr().out


def test_completion_includes_blockquotes():
    for shell in ("bash", "zsh", "fish"):
        assert "blockquotes" in generate_completion(shell)
