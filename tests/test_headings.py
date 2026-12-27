"""Tests for ``skillpack headings`` hierarchy checking (0.51.0)."""

import json
import os

import pytest

from skillpack import (Heading, HeadingIssue, HeadingsReport,
                       SkillpackError, build_headings,
                       check_headings, generate_completion,
                       render_headings, write_headings)
from skillpack.cli import main


def make_skill(root, name="alpha", body="", files=None):
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: A test skill. Use when testing.\\n"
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


def test_atx_levels_text_and_closing_hashes():
    text = ("# Title\n\n## **Bold** [link](x.md) `code` ##\n\n"
            "### Deep ###\n\n###### Six\n")
    file = check_headings(text, source="a.md")
    assert [(h.level, h.text, h.style, h.line)
            for h in file.headings] == [
        (1, "Title", "atx", 1),
        (2, "Bold link code", "atx", 3),
        (3, "Deep", "atx", 5),
        (6, "Six", "atx", 7),
    ]
    assert all(isinstance(h, Heading) for h in file.headings)
    assert file.headings[0].source == "a.md"
    assert file.headings[1].words == 3
    # h3 -> h6 deepens by three: one skipped-level issue.
    assert kinds(file) == ["skipped_level"]
    assert "skipping h4, h5" in file.issues[0].message


def test_not_headings():
    text = ("#5 bolt\n\n####### seven\n\n    # indented code\n\n"
            "\\# escaped\n\n> # quoted\n\n# Real\n")
    file = check_headings(text)
    assert [(h.level, h.text) for h in file.headings] == [
        (1, "Real")]
    assert file.issues == []


def test_setext_h1_and_h2():
    text = "Title\n=====\n\nSection\n-------\n\nSub\n---\n"
    file = check_headings(text)
    assert [(h.level, h.text, h.style, h.line)
            for h in file.headings] == [
        (1, "Title", "setext", 1),
        (2, "Section", "setext", 4),
        (2, "Sub", "setext", 7),
    ]
    assert file.issues == []


def test_setext_lookalikes_are_not_headings():
    # Blank line before --- is a thematic break; list items and
    # quotes cannot be Setext text; an ATX heading underlined is
    # still just the ATX heading.
    text = ("Para.\n\n---\n\n- item\n---\n\n> quote\n===\n\n"
            "# ATX\n===\n")
    file = check_headings(text)
    assert [(h.level, h.text, h.style) for h in file.headings] \
        == [(1, "ATX", "atx")]
    assert file.issues == []


def test_skipped_level_and_jump_back_up():
    text = ("# Title\n\n### Too deep\n\n#### Deeper still\n\n"
            "## Back up\n\n### One down\n\n# Second title\n")
    file = check_headings(text)
    # h1->h3 skips; h3->h4 and h4->h2 (jump up) and h2->h3 are
    # fine; the second h1 is its own issue, not a skip.
    assert kinds(file) == ["skipped_level", "multiple_h1"]
    assert file.issues[0].line == 3
    assert "h1 to h3, skipping h2" in file.issues[0].message
    assert isinstance(file.issues[0], HeadingIssue)


def test_jump_up_then_skip_measured_from_previous():
    text = "# T\n\n## A\n\n### B\n\n#### C\n\n## D\n\n#### E\n"
    file = check_headings(text)
    assert kinds(file) == ["skipped_level"]
    assert file.issues[0].line == 11  # h2 -> h4 after jumping up


def test_first_heading_sets_starting_level():
    file = check_headings("### Fragment\n\n#### Nested\n\n## Up\n")
    assert kinds(file) == []
    file = check_headings("## Fragment\n\n#### Skips h3\n")
    assert kinds(file) == ["skipped_level"]


def test_multiple_h1_atx_and_setext():
    text = "# One\n\n## A\n\nTwo\n===\n\n# Three\n"
    file = check_headings(text)
    assert kinds(file) == ["multiple_h1", "multiple_h1"]
    assert "second h1" in file.issues[0].message
    assert "first at line 1" in file.issues[0].message
    assert "third h1" in file.issues[1].message


def test_empty_headings():
    text = "# Title\n\n##\n\n##   \n\n## ##\n\n# #\n\n## ![](x.png)\n"
    file = check_headings(text)
    assert [h.empty for h in file.headings] == [
        False, True, True, True, True, True]
    assert kinds(file).count("empty_heading") == 5
    # The empty '# #' is also a second h1.
    assert "multiple_h1" in kinds(file)
    assert all(h.text == "" for h in file.headings[1:])


def test_empty_heading_still_counts_for_hierarchy():
    # An empty h3 between h1 and h2: the skip is h1 -> h3, and
    # h3 -> h2 jumping up is fine.
    file = check_headings("# T\n\n###\n\n## A\n")
    assert kinds(file) == ["empty_heading", "skipped_level"]


def test_code_frontmatter_and_comments_skipped():
    text = ("---\nname: x\ndescription: '# not a heading'\n---\n\n"
            "# Real\n\n```\n# fenced\n## also fenced\n```\n\n"
            "~~~\n### tilde fenced\n~~~\n\n"
            "<!-- # comment -->\n<!-- multi\n## comment\n-->\n\n"
            "## Also real\n")
    file = check_headings(text)
    assert [(h.level, h.text) for h in file.headings] == [
        (1, "Real"), (2, "Also real")]
    assert file.issues == []


def test_no_headings():
    file = check_headings("Just a paragraph.\n\n- a list\n")
    assert file.headings == []
    assert file.issues == []


def test_build_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha", body="### Skipped\n",
               files={"guide.md": "## Guide\n\n#### Deep\n"})
    make_skill(tmp_path, "beta", body="## Fine\n\n### Also fine\n")
    report = build_headings(tmp_path)
    assert isinstance(report, HeadingsReport)
    assert report.kind == "library"
    summary = report.summary
    assert summary["files"] == 3
    assert summary["headings"] == 7
    assert summary["h1"] == 2
    assert summary["h2"] == 2
    assert summary["h3"] == 2
    assert summary["h4"] == 1
    assert summary["atx"] == 7
    assert summary["setext"] == 0
    assert summary["skipped_levels"] == 2
    assert summary["multiple_h1"] == 0
    assert summary["empty_headings"] == 0
    assert summary["files_with_issues"] == 2
    assert summary["issues"] == 2
    assert summary["errors"] == 0
    assert report.any_issues
    # Hierarchy never crosses files: guide.md starts at h2 (fine)
    # and its own h2 -> h4 is the skip.
    guide = [f for f in report.files
             if f.path == "alpha/guide.md"][0]
    assert kinds(guide) == ["skipped_level"]

    single = build_headings(tmp_path / "alpha")
    assert single.kind == "skill"
    assert single.summary["files"] == 2


def test_build_single_file(tmp_path):
    doc = tmp_path / "doc.markdown"
    doc.write_text("Title\n=====\n\n## A\n", encoding="utf-8")
    report = build_headings(doc)
    assert report.kind == "file"
    assert report.files[0].path == "doc.markdown"
    assert report.summary["setext"] == 1
    assert report.summary["issues"] == 0


def test_build_errors(tmp_path):
    with pytest.raises(SkillpackError):
        build_headings(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("hi", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_headings(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_headings(empty)


def test_symlinks_never_followed_and_caches_excluded(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="## Fine\n")
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\n\n# Again\n", encoding="utf-8")
    os.symlink(outside, skill / "linked.md")
    cache = skill / "__pycache__"
    cache.mkdir()
    (cache / "cached.md").write_text("# Cached\n", encoding="utf-8")
    report = build_headings(skill)
    assert [f.path for f in report.files] == ["SKILL.md"]
    assert report.summary["headings"] == 2
    with pytest.raises(SkillpackError):
        build_headings(skill / "linked.md")


def test_unreadable_file_is_error_not_failure(tmp_path):
    make_skill(tmp_path, "alpha", body="## Fine\n",
               files={"bad.md": b"\xff\xfe not utf-8 # x"})
    report = build_headings(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["headings"] == 2
    bad = [f for f in report.files if f.path == "bad.md"][0]
    assert bad.error


def test_render_and_json_shape(tmp_path):
    make_skill(tmp_path, "alpha",
               body="### Skipped\n\n# Again\n\n##\n",
               files={"plain.md": "No headings here.\n"})
    report = build_headings(tmp_path / "alpha")
    text = render_headings(report)
    assert "1 skipped level(s)" in text.splitlines()[0]
    assert "1 multiple h1(s)" in text.splitlines()[0]
    assert "1 empty" in text.splitlines()[0]
    assert "H1 'alpha' (line 5, atx)" in text
    assert "[skipped level]" in text
    assert "[multiple h1]" in text
    assert "[empty]" in text
    assert "(no headings)" in text
    data = report.to_dict()
    assert data["kind"] == "skill"
    assert data["summary"]["headings"] == 4
    assert data["summary"]["files_without_headings"] == 1
    file = data["files"][0]
    assert file["headings"][1] == {
        "source": "SKILL.md", "line": 7, "level": 3,
        "text": "Skipped", "style": "atx", "words": 1,
        "empty": False}
    assert {i["kind"] for i in file["issues"]} == {
        "skipped_level", "multiple_h1", "empty_heading"}
    json.dumps(data)  # serialisable


def test_write_atomic_refusals_and_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="## Fine\n")
    report = build_headings(skill)
    out = tmp_path / "deep" / "headings.txt"
    assert write_headings(report, out) == out
    assert "2 heading(s)" in out.read_text(encoding="utf-8")
    out.chmod(0o640)
    write_headings(report, out, as_json=True)
    assert json.loads(out.read_text(encoding="utf-8"))["kind"] \
        == "skill"
    assert out.stat().st_mode & 0o777 == 0o640
    with pytest.raises(SkillpackError):
        write_headings(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    os.symlink(out, link)
    with pytest.raises(SkillpackError):
        write_headings(report, link)


def test_cli_text_json_strict_and_output(tmp_path, capsys):
    skill = make_skill(tmp_path, "alpha", body="### Skipped\n")
    assert main(["headings", str(skill)]) == 0
    out = capsys.readouterr().out
    assert "1 skipped level(s)" in out
    assert main(["headings", str(skill), "--strict"]) == 1
    capsys.readouterr()
    assert main(["headings", str(skill), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["skipped_levels"] == 1
    dest = tmp_path / "report.txt"
    assert main(["headings", str(skill), "-o", str(dest)]) == 0
    assert "headings: 2 heading(s)" in capsys.readouterr().out
    assert dest.exists()
    assert main(["headings", str(tmp_path / "missing")]) == 1


def test_cli_clean_skill_passes_strict(tmp_path, capsys):
    skill = make_skill(tmp_path, "alpha",
                       body="## Fine\n\n### Also fine\n\n## Back\n")
    assert main(["headings", str(skill), "--strict"]) == 0
    assert "(no headings)" not in capsys.readouterr().out


def test_completion_includes_headings():
    for shell in ("bash", "zsh", "fish"):
        assert "headings" in generate_completion(shell)
