"""Tests for ``skillpack todos`` work-marker inventory (0.47.0)."""

import json
import os

import pytest

from skillpack import (ACTIONABLE_KINDS, MARKER_KINDS, SkillpackError,
                       TodoMarker, TodosReport, build_todos,
                       extract_todos, generate_completion,
                       render_todos, write_todos)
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


def test_extract_all_kinds_with_file_line_column_text():
    text = ("# T\n\nTODO: first\nFIXME - second\nXXX check\n"
            "HACK: fourth\nNOTE: fifth\n")
    markers = extract_todos(text, source="a.md")
    assert [m.kind for m in markers] == list(MARKER_KINDS)
    assert all(isinstance(m, TodoMarker) for m in markers)
    first = markers[0]
    assert (first.source, first.line, first.column) == ("a.md", 3, 1)
    assert [m.text for m in markers] == [
        "first", "second", "check", "fourth", "fifth"]
    assert [m.actionable for m in markers] == [
        True, True, False, False, False]
    assert ACTIONABLE_KINDS == ("TODO", "FIXME")
    assert all(m.context == "prose" and m.owner is None
               for m in markers)


def test_owner_captured_and_bare_marker_has_empty_text():
    markers = extract_todos("TODO(alice): ship it\nFIXME\nNOTE()\n")
    assert markers[0].owner == "alice"
    assert markers[0].text == "ship it"
    assert markers[1].text == "" and markers[1].owner is None
    # Empty parentheses are not an owner; they stay in the text.
    assert markers[2].owner is None and markers[2].text == "()"


def test_uppercase_only_and_no_identifier_or_escape_matches():
    text = ("note that a hack and todo are prose here\n"
            "TODOS HACKED NOTES XXXX my_TODO TODO2\n"
            "\\TODO escaped\n"
            "real TODO here\n")
    markers = extract_todos(text)
    assert [(m.line, m.kind, m.text) for m in markers] == [
        (4, "TODO", "here")]


def test_multiple_markers_on_one_line_split_text():
    markers = extract_todos("TODO: one FIXME: two NOTE: three\n")
    assert [(m.kind, m.text) for m in markers] == [
        ("TODO", "one"), ("FIXME", "two"), ("NOTE", "three")]
    assert [m.column for m in markers] == [1, 11, 22]


def test_frontmatter_code_and_comment_contexts():
    text = ("---\nname: x\ndescription: TODO: fill this in\n---\n"
            "# T\n"
            "TODO: prose\n"
            "<!-- FIXME: hidden reminder -->\n"
            "```python\n# HACK: unfinished example\n```\n"
            "~~~\nNOTE: tilde fence\n~~~\n")
    markers = extract_todos(text)
    assert [(m.kind, m.context) for m in markers] == [
        ("TODO", "frontmatter"), ("TODO", "prose"),
        ("FIXME", "comment"), ("HACK", "code"), ("NOTE", "code")]
    assert markers[2].text == "hidden reminder"


def test_multiline_html_comment_context():
    text = ("<!-- start\nTODO: inside the comment\nend -->\n"
            "NOTE: back in prose\n")
    markers = extract_todos(text)
    assert [(m.kind, m.context) for m in markers] == [
        ("TODO", "comment"), ("NOTE", "prose")]


def test_inline_code_span_is_a_mention_not_a_marker():
    text = ("Write `TODO:` at the start. TODO: real one, "
            "mentioning `code` in its text\n")
    markers = extract_todos(text)
    assert len(markers) == 1
    assert markers[0].text == "real one, mentioning `code` in its text"


def test_unclosed_fence_and_unclosed_frontmatter():
    fenced = extract_todos("```\nTODO: still code\n")
    assert [(m.kind, m.context) for m in fenced] == [("TODO", "code")]
    # Unclosed frontmatter is body, as elsewhere in skillpack.
    unclosed = extract_todos("---\nTODO: body after all\n")
    assert [(m.kind, m.context) for m in unclosed] == [
        ("TODO", "prose")]


def test_build_skill_scans_every_markdown_file(tmp_path):
    skill = make_skill(
        tmp_path, body="TODO: in skill\n",
        files={"notes.md": "NOTE: in notes\n",
               "sub/deep.markdown": "FIXME: deep\n",
               "script.py": "# TODO: not markdown, not scanned\n"})
    report = build_todos(skill)
    assert isinstance(report, TodosReport)
    assert report.kind == "skill"
    assert [(m.source, m.kind) for m in report.markers] == [
        ("SKILL.md", "TODO"), ("notes.md", "NOTE"),
        ("sub/deep.markdown", "FIXME")]
    summary = report.summary
    assert summary["files"] == 3 and summary["markers"] == 3
    assert summary["actionable"] == 2
    assert summary["todo"] == summary["note"] == summary["fixme"] == 1
    assert summary["xxx"] == summary["hack"] == 0
    assert summary["files_with_markers"] == 3
    assert summary["errors"] == 0
    assert report.any_actionable


def test_build_library_and_single_file(tmp_path):
    make_skill(tmp_path, "alpha", body="TODO: a\n")
    make_skill(tmp_path, "beta", body="NOTE: b\n")
    report = build_todos(tmp_path)
    assert report.kind == "library"
    assert [m.source for m in report.markers] == [
        "alpha/SKILL.md", "beta/SKILL.md"]
    single = build_todos(tmp_path / "alpha" / "SKILL.md")
    assert single.kind == "file"
    assert single.files[0].path == "SKILL.md"
    assert single.markers[0].source == "SKILL.md"


def test_no_markers_is_a_clean_report(tmp_path):
    skill = make_skill(tmp_path, body="All done here.\n")
    report = build_todos(skill)
    assert report.markers == [] and not report.any_actionable
    assert "(no markers)" in render_todos(report)


def test_render_shows_file_line_kind_context_and_text(tmp_path):
    skill = make_skill(tmp_path, body="TODO(alice): write it\n")
    rendered = render_todos(build_todos(skill))
    assert "1 marker(s), 1 actionable, 0 error(s)" in rendered
    assert "SKILL.md:8: TODO(alice) (prose): write it" in rendered


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError):
        build_todos(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("TODO: x\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_todos(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_todos(empty)


def test_symlinks_not_followed_and_caches_excluded(tmp_path):
    skill = make_skill(
        tmp_path, body="TODO: real\n",
        files={"__pycache__/cached.md": "TODO: cached\n",
               ".git/hidden.md": "TODO: version control\n"})
    outside = tmp_path / "outside.md"
    outside.write_text("TODO: outside\n", encoding="utf-8")
    try:
        os.symlink(outside, skill / "linked.md")
        os.symlink(skill, tmp_path / "linked-skill")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    report = build_todos(skill)
    assert [m.text for m in report.markers] == ["real"]
    with pytest.raises(SkillpackError):
        build_todos(tmp_path / "linked-skill")
    with pytest.raises(SkillpackError):
        build_todos(skill / "linked.md")


def test_unreadable_file_is_an_error_not_a_stop(tmp_path):
    skill = make_skill(
        tmp_path, body="TODO: readable\n",
        files={"broken.md": b"\xff\xfe TODO: not utf-8\n"})
    report = build_todos(skill)
    assert [m.text for m in report.markers] == ["readable"]
    assert report.summary["errors"] == 1
    assert "could not be read" in render_todos(report)


def test_cli_text_json_and_strict_exit_codes(tmp_path, capsys):
    skill = make_skill(tmp_path, body="NOTE: only a note\n")
    assert main(["todos", str(skill)]) == 0
    assert "NOTE (prose): only a note" in capsys.readouterr().out
    # NOTE alone never fails --strict.
    assert main(["todos", str(skill), "--strict"]) == 0
    capsys.readouterr()
    (skill / "SKILL.md").write_text(
        (skill / "SKILL.md").read_text(encoding="utf-8")
        + "FIXME: now actionable\n", encoding="utf-8")
    assert main(["todos", str(skill)]) == 0
    capsys.readouterr()
    assert main(["todos", str(skill), "--strict"]) == 1
    capsys.readouterr()
    assert main(["todos", str(skill), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["kind"] == "skill"
    assert payload["summary"]["markers"] == 2
    assert payload["summary"]["actionable"] == 1
    marker = payload["files"][0]["markers"][1]
    assert marker["kind"] == "FIXME" and marker["actionable"] is True
    assert marker["source"] == "SKILL.md" and marker["line"] == 9


def test_cli_bad_path_exits_1(tmp_path, capsys):
    assert main(["todos", str(tmp_path / "nope")]) == 1
    assert "error:" in capsys.readouterr().err


def test_write_output_atomically_and_json(tmp_path, capsys):
    skill = make_skill(tmp_path, body="TODO: write me\n")
    out = tmp_path / "reports" / "todos.txt"
    assert main(["todos", str(skill), "-o", str(out)]) == 0
    assert "1 marker(s)" in capsys.readouterr().out
    assert "TODO (prose): write me" in out.read_text(encoding="utf-8")
    assert not list(out.parent.glob("*.tmp"))
    report = build_todos(skill)
    json_out = write_todos(report, tmp_path / "todos.json",
                           as_json=True)
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["summary"]["todo"] == 1
    # Overwriting an existing non-source file keeps its permissions.
    json_out.chmod(0o640)
    write_todos(report, json_out)
    assert json_out.stat().st_mode & 0o777 == 0o640


def test_write_refuses_to_overwrite_source(tmp_path):
    skill = make_skill(tmp_path, body="TODO: keep me\n",
                       files={"notes.md": "NOTE: keep me too\n"})
    report = build_todos(skill)
    for target in (skill / "SKILL.md", skill / "notes.md"):
        before = target.read_text(encoding="utf-8")
        with pytest.raises(SkillpackError):
            write_todos(report, target)
        assert target.read_text(encoding="utf-8") == before
    # A relative spelling of the same source is refused too.
    with pytest.raises(SkillpackError):
        write_todos(report, skill / "sub" / ".." / "SKILL.md")
    # Single-file report: its own file is the source.
    single = build_todos(skill / "SKILL.md")
    with pytest.raises(SkillpackError):
        write_todos(single, skill / "SKILL.md")
    # But a new report file inside the skill folder is fine.
    written = write_todos(report, skill / "todos-report.txt")
    assert written.exists()


def test_write_refuses_symlinked_destination(tmp_path):
    skill = make_skill(tmp_path, body="TODO: x\n")
    target = tmp_path / "target.txt"
    target.write_text("original\n", encoding="utf-8")
    link = tmp_path / "link.txt"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        write_todos(build_todos(skill), link)
    assert target.read_text(encoding="utf-8") == "original\n"


def test_cli_output_refusing_source_exits_1(tmp_path, capsys):
    skill = make_skill(tmp_path, body="TODO: keep me\n")
    before = (skill / "SKILL.md").read_text(encoding="utf-8")
    assert main(["todos", str(skill), "-o",
                 str(skill / "SKILL.md")]) == 1
    assert "refusing to overwrite" in capsys.readouterr().err
    assert (skill / "SKILL.md").read_text(encoding="utf-8") == before


def test_completion_includes_todos():
    for shell in ("bash", "zsh", "fish"):
        assert "todos" in generate_completion(shell)
