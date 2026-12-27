"""Tests for ``skillpack lists`` list checking (0.52.0)."""

import json
import os

import pytest

from skillpack import (ListIssue, ListItem, ListsReport,
                       SkillpackError, build_lists, check_lists,
                       generate_completion, render_lists,
                       write_lists)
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


def test_bullet_and_ordered_items():
    text = ("- **Bold** step\n- [link](x.md) step\n\n"
            "1. First\n2. Second\n")
    file = check_lists(text, source="a.md")
    assert [(i.kind, i.marker, i.number, i.text, i.line)
            for i in file.items] == [
        ("bullet", "-", None, "Bold step", 1),
        ("bullet", "-", None, "link step", 2),
        ("ordered", "1.", 1, "First", 4),
        ("ordered", "2.", 2, "Second", 5),
    ]
    assert all(isinstance(i, ListItem) for i in file.items)
    assert file.items[0].source == "a.md"
    assert file.items[0].words == 2
    assert file.issues == []


def test_not_items():
    text = ("-5 degrees\n\n2026 was a year\n\n> - quoted\n\n"
            "- - -\n\n* * *\n\n---\n\n- real\n")
    file = check_lists(text)
    assert [(i.marker, i.text) for i in file.items] == [
        ("-", "real")]
    assert file.issues == []


def test_empty_items():
    text = "-\n-   \n1.\n- [ ]\n- [x]\n- full\n"
    file = check_lists(text)
    assert [i.empty for i in file.items] == [
        True, True, True, True, True, False]
    assert kinds(file) == ["empty_item"] * 5
    assert [issue.line for issue in file.issues] == [1, 2, 3, 4, 5]


def test_ordered_start_number_respected():
    file = check_lists("3. three\n4. four\n5. five\n")
    assert kinds(file) == []
    file = check_lists("0. zero\n1. one\n")
    assert kinds(file) == []


def test_numbering_breaks():
    text = "1. a\n2. b\n2. repeat\n5. skip\n6. after\n"
    file = check_lists(text)
    # One issue per slip; the written number resets expectation,
    # so 5 -> 6 is fine after the skip to 5.
    assert kinds(file) == ["numbering_break", "numbering_break"]
    assert file.issues[0].line == 3
    assert "numbered 2, expected 3" in file.issues[0].message
    assert isinstance(file.issues[0], ListIssue)
    assert "numbered 5, expected 3" in file.issues[1].message


def test_numbering_restart_after_paragraph_is_new_list():
    text = ("1. a\n2. b\n\nSome prose.\n\n1. x\n2. y\n\n"
            "More prose.\n\n7. seven\n8. eight\n")
    assert kinds(check_lists(text)) == []


def test_loose_list_and_continuations_keep_numbering():
    text = ("1. a\n\n2. b\n   continuation line\nlazy line\n\n"
            "3. c\n")
    file = check_lists(text)
    assert [i.number for i in file.items] == [1, 2, 3]
    assert file.issues == []


def test_two_blank_lines_end_list():
    text = "1. a\n2. b\n\n\n1. restart\n2. fine\n"
    assert kinds(check_lists(text)) == []


def test_nested_ordered_numbering_independent():
    text = ("1. a\n   1. nested\n   3. break\n2. b\n   1. again\n"
            "   2. fine\n3. c\n")
    file = check_lists(text)
    assert kinds(file) == ["numbering_break"]
    assert file.issues[0].line == 3
    assert [i.depth for i in file.items] == [1, 2, 2, 1, 2, 2, 1]


def test_delimiter_change_starts_new_list():
    text = "1. a\n2. b\n1) x\n2) y\n"
    assert kinds(check_lists(text)) == []


def test_mixed_markers_same_list():
    text = "- a\n* b\n+ c\n- d\n"
    file = check_lists(text)
    assert kinds(file) == ["mixed_marker", "mixed_marker"]
    assert "marker '*' differs from '-'" in file.issues[0].message
    assert "marker '+' differs from '-'" in file.issues[1].message


def test_mixed_markers_later_list_same_indent():
    text = "- a\n- b\n\nProse.\n\n* x\n* y\n"
    file = check_lists(text)
    assert kinds(file) == ["mixed_marker", "mixed_marker"]
    assert [issue.line for issue in file.issues] == [6, 7]


def test_different_indent_may_use_different_marker():
    text = "- a\n  * nested\n  * nested two\n- b\n"
    file = check_lists(text)
    assert file.issues == []
    assert [i.depth for i in file.items] == [1, 2, 2, 1]


def test_mixed_markers_nested_level():
    text = "- a\n  - nested\n  + mixed\n- b\n"
    file = check_lists(text)
    assert kinds(file) == ["mixed_marker"]
    assert file.issues[0].line == 3


def test_valid_checkboxes():
    text = ("- [ ] to do\n- [] also to do\n- [x] done\n"
            "- [X] also done\n")
    file = check_lists(text)
    assert [i.task for i in file.items] == [
        "unchecked", "unchecked", "checked", "checked"]
    assert [i.text for i in file.items] == [
        "to do", "also to do", "done", "also done"]
    assert file.issues == []


def test_bad_checkboxes():
    text = ("- [y] maybe\n- [xx] twice\n- [  ] wide\n"
            "- [x]run into text\n- [-] dash\n")
    file = check_lists(text)
    assert kinds(file) == ["bad_checkbox"] * 5
    assert all(i.task == "invalid" for i in file.items)
    assert "'[y]' is not a checkbox" in file.issues[0].message


def test_bracketed_text_is_not_checkbox():
    text = ("- [guide](guide.md) link\n- [ab] shortcut reference\n"
            "- [1] citation\n- [longer bracket] text\n")
    file = check_lists(text)
    assert [i.task for i in file.items] == [None] * 4
    assert file.issues == []


def test_code_frontmatter_and_comments_skipped():
    text = ("---\nname: x\ntags:\n  - frontmatter\n---\n\n"
            "- real\n\n```\n- fenced\n1. also fenced\n```\n\n"
            "~~~\n* tilde fenced\n~~~\n\n"
            "    - indented code\n    1. indented too\n\n"
            "<!-- - comment -->\n<!-- multi\n- comment\n-->\n\n"
            "- also real\n")
    file = check_lists(text)
    assert [i.text for i in file.items] == ["real", "also real"]
    assert file.issues == []


def test_indented_nested_item_under_parent():
    text = "1. a\n    - nested four spaces\n2. b\n"
    file = check_lists(text)
    assert [(i.marker, i.depth) for i in file.items] == [
        ("1.", 1), ("-", 2), ("2.", 1)]
    assert file.issues == []


def test_paragraph_interruption_rules():
    # Ordered lists interrupting a paragraph must start at 1;
    # an empty item cannot interrupt one at all.
    text = "Some prose\n2026. not a list\n-\n\n1. real\n2. list\n"
    file = check_lists(text)
    assert [i.number for i in file.items] == [1, 2]
    assert file.issues == []


def test_no_lists():
    file = check_lists("Just a paragraph.\n\n# Heading\n")
    assert file.items == []
    assert file.issues == []


def test_build_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha",
               body="- a\n* mixed\n\n1. one\n3. break\n",
               files={"guide.md": "- [ ] todo\n- [y] bad\n-\n"})
    make_skill(tmp_path, "beta", body="- fine\n- [x] done\n")
    report = build_lists(tmp_path)
    assert isinstance(report, ListsReport)
    assert report.kind == "library"
    summary = report.summary
    assert summary["files"] == 3
    assert summary["items"] == 9
    assert summary["bullet_items"] == 7
    assert summary["ordered_items"] == 2
    assert summary["task_items"] == 2
    assert summary["empty_items"] == 1
    assert summary["numbering_breaks"] == 1
    assert summary["mixed_markers"] == 1
    assert summary["bad_checkboxes"] == 1
    assert summary["files_with_issues"] == 2
    assert summary["issues"] == 4
    assert summary["errors"] == 0
    assert report.any_issues
    # Markers and numbering never carry across files.
    beta = [f for f in report.files if f.path == "beta/SKILL.md"][0]
    assert beta.issues == []

    single = build_lists(tmp_path / "alpha")
    assert single.kind == "skill"
    assert single.summary["files"] == 2


def test_build_single_file(tmp_path):
    doc = tmp_path / "doc.markdown"
    doc.write_text("- a\n- b\n", encoding="utf-8")
    report = build_lists(doc)
    assert report.kind == "file"
    assert report.files[0].path == "doc.markdown"
    assert report.summary["items"] == 2
    assert report.summary["issues"] == 0


def test_build_errors(tmp_path):
    with pytest.raises(SkillpackError):
        build_lists(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("hi", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_lists(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_lists(empty)


def test_symlinks_never_followed_and_caches_excluded(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="- fine\n")
    outside = tmp_path / "outside.md"
    outside.write_text("- outside\n* mixed\n", encoding="utf-8")
    os.symlink(outside, skill / "linked.md")
    cache = skill / "__pycache__"
    cache.mkdir()
    (cache / "cached.md").write_text("- cached\n", encoding="utf-8")
    report = build_lists(skill)
    assert [f.path for f in report.files] == ["SKILL.md"]
    assert report.summary["items"] == 1
    with pytest.raises(SkillpackError):
        build_lists(skill / "linked.md")


def test_unreadable_file_is_error_not_failure(tmp_path):
    make_skill(tmp_path, "alpha", body="- fine\n",
               files={"bad.md": b"\xff\xfe not utf-8 - x"})
    report = build_lists(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["items"] == 1
    bad = [f for f in report.files if f.path == "bad.md"][0]
    assert bad.error


def test_render_and_json_shape(tmp_path):
    make_skill(tmp_path, "alpha",
               body="- a\n* mixed\n\n1. one\n3. break\n- [y] bad\n-\n",
               files={"plain.md": "No lists here.\n"})
    report = build_lists(tmp_path / "alpha")
    text = render_lists(report)
    assert "1 empty" in text.splitlines()[0]
    assert "4 issue(s)" in text.splitlines()[0]
    assert "- 'a' (line 8)" in text
    assert "[mixed marker]" in text
    assert "[numbering break]" in text
    assert "[bad checkbox]" in text
    assert "[empty]" in text
    assert "(no lists)" in text
    data = report.to_dict()
    assert data["kind"] == "skill"
    assert data["summary"]["items"] == 6
    assert data["summary"]["files_without_lists"] == 1
    file = data["files"][0]
    assert file["items"][0] == {
        "source": "SKILL.md", "line": 8, "indent": 0, "depth": 1,
        "kind": "bullet", "marker": "-", "number": None,
        "text": "a", "words": 1, "empty": False, "task": None}
    assert {i["kind"] for i in file["issues"]} == {
        "mixed_marker", "numbering_break", "bad_checkbox",
        "empty_item"}
    json.dumps(data)  # serialisable


def test_write_atomic_refusals_and_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="- fine\n")
    report = build_lists(skill)
    out = tmp_path / "deep" / "lists.txt"
    assert write_lists(report, out) == out
    assert "1 item(s)" in out.read_text(encoding="utf-8")
    out.chmod(0o640)
    write_lists(report, out, as_json=True)
    assert json.loads(out.read_text(encoding="utf-8"))["kind"] \
        == "skill"
    assert out.stat().st_mode & 0o777 == 0o640
    with pytest.raises(SkillpackError):
        write_lists(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    os.symlink(out, link)
    with pytest.raises(SkillpackError):
        write_lists(report, link)


def test_cli_text_json_strict_and_output(tmp_path, capsys):
    skill = make_skill(tmp_path, "alpha", body="- a\n* mixed\n")
    assert main(["lists", str(skill)]) == 0
    out = capsys.readouterr().out
    assert "1 issue(s)" in out
    assert main(["lists", str(skill), "--strict"]) == 1
    capsys.readouterr()
    assert main(["lists", str(skill), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["mixed_markers"] == 1
    dest = tmp_path / "report.txt"
    assert main(["lists", str(skill), "-o", str(dest)]) == 0
    assert "lists: 2 item(s)" in capsys.readouterr().out
    assert dest.exists()
    assert main(["lists", str(tmp_path / "missing")]) == 1


def test_cli_clean_skill_passes_strict(tmp_path, capsys):
    skill = make_skill(tmp_path, "alpha",
                       body="- fine\n- [x] done\n\n1. one\n2. two\n")
    assert main(["lists", str(skill), "--strict"]) == 0
    assert "(no lists)" not in capsys.readouterr().out


def test_completion_includes_lists():
    for shell in ("bash", "zsh", "fish"):
        assert "lists" in generate_completion(shell)
