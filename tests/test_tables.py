"""Tests for ``skillpack tables`` Markdown table extraction (0.45.0)."""

import json
import os

import pytest

from skillpack import (MarkdownTable, SkillpackError, TablesReport,
                       build_tables, extract_tables,
                       generate_completion, render_tables, write_tables)
from skillpack.cli import main

TABLE = ("| Option | Cost | Note |\n"
         "| :--- | ---: | :---: |\n"
         "| Fast | 10 | quick |\n"
         "| Slow | 2 | steady |\n")


def make_skill(root, name="alpha", files=None):
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: A test skill. Use when testing.\n"
        f"---\n\n# {name}\n\n{TABLE}", encoding="utf-8")
    for rel, content in (files or {}).items():
        target = d / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return d


def test_extract_basic_table_with_alignments():
    tables = extract_tables(f"# T\n\n{TABLE}\nDone.\n", source="a.md")
    assert len(tables) == 1
    table = tables[0]
    assert isinstance(table, MarkdownTable)
    assert table.source == "a.md"
    assert (table.start_line, table.end_line) == (3, 6)
    assert table.headers == ["Option", "Cost", "Note"]
    assert table.alignments == ["left", "right", "center"]
    assert table.rows == [["Fast", "10", "quick"],
                          ["Slow", "2", "steady"]]
    assert table.columns == 3 and table.issues == []


def test_no_outer_pipes_and_none_alignment():
    tables = extract_tables("A | B\n--- | ---\n1 | 2\n")
    assert tables[0].headers == ["A", "B"]
    assert tables[0].alignments == ["none", "none"]
    assert tables[0].rows == [["1", "2"]]


def test_escaped_pipe_and_code_span_pipe_are_cell_text():
    text = ("| Expr | Meaning |\n| --- | --- |\n"
            "| a \\| b | or |\n| `x|y` | code |\n")
    table = extract_tables(text)[0]
    assert table.rows == [["a | b", "or"], ["`x|y`", "code"]]
    assert table.issues == []


def test_ragged_rows_padded_truncated_and_flagged():
    text = ("| A | B | C |\n| --- | --- | --- |\n"
            "| 1 | 2 |\n| 1 | 2 | 3 | 4 |\n| 1 | 2 | 3 |\n")
    table = extract_tables(text)[0]
    assert table.rows == [["1", "2", ""], ["1", "2", "3"],
                          ["1", "2", "3"]]
    assert [(i.line, i.kind) for i in table.issues] == [
        (3, "ragged_row"), (4, "ragged_row")]
    assert "row has 2 cell(s)" in table.issues[0].message


def test_delimiter_mismatch_flagged_and_normalised():
    table = extract_tables("| A | B | C |\n| :--- |\n| 1 | 2 | 3 |\n")[0]
    assert table.alignments == ["left", "none", "none"]
    assert [(i.line, i.kind) for i in table.issues] == [
        (2, "delimiter_mismatch")]
    wide = extract_tables("| A |\n| --- | ---: |\n| 1 |\n")[0]
    assert wide.alignments == ["none"]
    assert wide.issues[0].kind == "delimiter_mismatch"


def test_empty_and_duplicate_headers_flagged():
    table = extract_tables("|  | Name | name |\n"
                           "| --- | --- | --- |\n| a | b | c |\n")[0]
    # The empty first header is a matrix corner cell, not a defect.
    assert [(i.line, i.kind) for i in table.issues] == [
        (1, "duplicate_header")]
    empty = extract_tables("| A |  | C |\n"
                           "| --- | --- | --- |\n| a | b | c |\n")[0]
    assert [(i.line, i.kind) for i in empty.issues] == [
        (1, "empty_header")]


def test_header_only_table_and_table_ends_at_blank_or_prose():
    tables = extract_tables(
        "| A | B |\n| --- | --- |\n\nprose\n\n"
        "| C | D |\n| --- | --- |\n| 1 | 2 |\nno pipe here\n"
        "| 3 | 4 |\n")
    assert len(tables) == 2
    assert tables[0].rows == [] and tables[0].end_line == 2
    assert tables[1].rows == [["1", "2"]]


def test_fenced_and_frontmatter_tables_skipped():
    text = ("---\nname: x\ndescription: y\n---\n"
            "```markdown\n| A | B |\n| --- | --- |\n| 1 | 2 |\n```\n"
            f"{TABLE}")
    tables = extract_tables(text)
    assert len(tables) == 1
    assert tables[0].headers == ["Option", "Cost", "Note"]


def test_non_tables_are_not_tables():
    # Setext heading, delimiter with junk, header without a pipe,
    # and a pipe line with no delimiter under it.
    assert extract_tables("Title\n---\n") == []
    assert extract_tables("| A | B |\n| --- | nope |\n| 1 | 2 |\n") == []
    assert extract_tables("just | prose\nmore prose\n") == []
    assert extract_tables("# A | B\n| --- | --- |\n") == []


def test_build_skill_library_and_file(tmp_path):
    make_skill(tmp_path, "alpha",
               {"notes.md": "A | B\n--- | ---\n1 | 2\n"})
    make_skill(tmp_path, "beta")
    report = build_tables(tmp_path)
    assert isinstance(report, TablesReport)
    assert report.kind == "library"
    assert report.summary == {"files": 3, "tables": 3, "rows": 5,
                              "columns": 8, "cells": 14,
                              "issues": 0, "errors": 0}
    assert not report.any_issues
    skill = build_tables(tmp_path / "alpha")
    assert skill.kind == "skill" and skill.summary["tables"] == 2
    single = build_tables(tmp_path / "alpha" / "notes.md")
    assert single.kind == "file"
    assert single.files[0].path == "notes.md"
    assert single.tables[0].source == "notes.md"


def test_unreadable_file_is_error_not_fatal(tmp_path):
    make_skill(tmp_path, "alpha", {"bad.md": b"\xff\xfe| A |\n"})
    report = build_tables(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["tables"] == 1
    assert main(["tables", str(tmp_path / "alpha")]) == 1


def test_bad_paths_refused(tmp_path):
    make_skill(tmp_path, "alpha")
    with pytest.raises(SkillpackError):
        build_tables(tmp_path / "missing")
    plain = tmp_path / "plain.txt"
    plain.write_text("hi\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_tables(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_tables(empty)
    assert main(["tables", str(tmp_path / "missing")]) == 1


def test_symlinks_never_followed(tmp_path):
    skill = make_skill(tmp_path, "alpha")
    outside = tmp_path / "outside.md"
    outside.write_text(TABLE, encoding="utf-8")
    try:
        os.symlink(outside, skill / "linked.md")
        os.symlink(skill, tmp_path / "link-skill")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    report = build_tables(skill)
    assert [f.path for f in report.files] == ["SKILL.md"]
    with pytest.raises(SkillpackError):
        build_tables(tmp_path / "link-skill")


def test_caches_excluded(tmp_path):
    make_skill(tmp_path, "alpha",
               {"__pycache__/cached.md": TABLE, ".git/x.md": TABLE})
    report = build_tables(tmp_path / "alpha")
    assert [f.path for f in report.files] == ["SKILL.md"]


def test_cli_text_json_strict_and_output(tmp_path, capsys):
    make_skill(tmp_path, "alpha",
               {"ragged.md": "| A | B |\n| --- | --- |\n| 1 |\n"})
    assert main(["tables", str(tmp_path / "alpha")]) == 0
    out = capsys.readouterr().out
    assert "2 table(s), 3 row(s), 1 issue(s)" in out
    assert "issue line 3: row has 1 cell(s)" in out
    assert main(["tables", str(tmp_path / "alpha"),
                 "--strict"]) == 1
    capsys.readouterr()
    assert main(["tables", str(tmp_path / "alpha"), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["kind"] == "skill"
    assert data["summary"]["tables"] == 2
    ragged = [f for f in data["files"]
              if f["path"] == "ragged.md"][0]["tables"][0]
    assert ragged["rows"] == [["1", ""]]
    assert ragged["issues"][0]["kind"] == "ragged_row"
    dest = tmp_path / "out" / "tables.json"
    assert main(["tables", str(tmp_path / "alpha"), "--json",
                 "-o", str(dest)]) == 0
    assert "->" in capsys.readouterr().out
    assert json.loads(dest.read_text(encoding="utf-8")) == data


def test_write_tables_atomic_and_symlink_refused(tmp_path):
    make_skill(tmp_path, "alpha")
    report = build_tables(tmp_path / "alpha")
    dest = tmp_path / "tables.txt"
    dest.write_text("old\n", encoding="utf-8")
    os.chmod(dest, 0o640)
    assert write_tables(report, dest) == dest
    assert dest.read_text(encoding="utf-8") == render_tables(report)
    assert (dest.stat().st_mode & 0o777) == 0o640
    link = tmp_path / "link.txt"
    try:
        os.symlink(dest, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        write_tables(report, link)


def test_render_escapes_pipes_in_cells():
    report_tables = extract_tables(
        "| A | B |\n| --- | --- |\n| x \\| y | z |\n")
    from skillpack import TablesFile
    report = TablesReport(
        path="p", kind="file",
        files=[TablesFile(path="a.md", tables=report_tables)])
    text = render_tables(report)
    assert "| x \\| y | z |" in text
    assert "alignments: none, none" in text


def test_completion_covers_tables():
    for shell in ("bash", "zsh", "fish"):
        assert "tables" in generate_completion(shell)
