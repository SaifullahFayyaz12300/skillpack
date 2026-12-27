"""Tests for ``skillpack footnotes`` footnote checking (0.50.0)."""

import json
import os

import pytest

from skillpack import (FootnoteDefinition, FootnoteReference,
                       FootnotesReport, SkillpackError,
                       build_footnotes, extract_footnotes,
                       generate_completion, render_footnotes,
                       write_footnotes)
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


def test_references_resolve_and_number_by_first_reference():
    text = ("Claim.[^b] Again.[^a] Once more.[^b]\n\n"
            "[^a]: Alpha.\n[^b]: Beta.\n")
    file = extract_footnotes(text, source="a.md")
    assert [(r.label, r.status, r.number) for r in file.references] \
        == [("b", "ok", 1), ("a", "ok", 2), ("b", "ok", 1)]
    assert all(isinstance(r, FootnoteReference)
               for r in file.references)
    assert all(isinstance(d, FootnoteDefinition)
               for d in file.definitions)
    by_label = {d.label: d for d in file.definitions}
    assert by_label["b"].references == 2
    assert by_label["b"].number == 1  # referenced first, defined last
    assert by_label["a"].used
    assert file.issues == []


def test_labels_match_case_insensitively():
    file = extract_footnotes("Text.[^NOTE]\n\n[^note]: The note.\n")
    assert file.references[0].status == "ok"
    assert file.definitions[0].references == 1
    assert file.issues == []


def test_definition_continuations_and_paragraphs():
    text = ("Text.[^1]\n\n"
            "[^1]: First line\n"
            "    continued here.\n"
            "\n"
            "    Second paragraph.\n"
            "\n"
            "After.\n")
    file = extract_footnotes(text)
    definition = file.definitions[0]
    assert definition.text == ("First line continued here. "
                               "Second paragraph.")
    assert (definition.line, definition.end_line) == (3, 6)
    assert definition.words == 6
    assert file.issues == []


def test_definition_text_on_indented_next_line():
    file = extract_footnotes("Text.[^1]\n\n[^1]:\n    Only here.\n")
    assert file.definitions[0].text == "Only here."
    assert file.issues == []


def test_blank_run_without_continuation_ends_definition():
    text = ("Text.[^1]\n\n[^1]: The note.\n\n\n"
            "    indented code, not part of the note\n")
    # The blank run is followed by an indented line, so by the
    # continuation rule it still belongs to the definition.
    file = extract_footnotes(text)
    assert file.definitions[0].end_line == 6
    text2 = "Text.[^1]\n\n[^1]: The note.\n\nPlain paragraph.\n"
    file2 = extract_footnotes(text2)
    assert file2.definitions[0].text == "The note."
    assert file2.definitions[0].end_line == 3


def test_reference_inside_definition_counts():
    text = ("Text.[^a]\n\n[^a]: Alpha, see also [^b].\n"
            "[^b]: Beta.\n")
    file = extract_footnotes(text)
    assert [r.label for r in file.references] == ["a", "b"]
    assert file.issues == []
    # The defining labels themselves are not references.
    assert len(file.references) == 2


def test_undefined_reference_with_suggestion():
    text = "Text.[^sourc] and [^zzzz].\n\n[^source]: The source.\n"
    file = extract_footnotes(text)
    assert [r.status for r in file.references] == [
        "undefined", "undefined"]
    assert file.references[0].suggestion == "source"
    assert file.references[1].suggestion is None
    kinds = [i.kind for i in file.issues]
    assert kinds.count("undefined_reference") == 2
    assert "unused_definition" in kinds
    assert "did you mean [^source]?" in file.issues[0].message


def test_unused_and_duplicate_definitions_first_wins():
    text = ("Text.[^1]\n\n[^1]: First.\n[^1]: Second.\n"
            "[^2]: Never cited.\n")
    file = extract_footnotes(text)
    assert [d.duplicate for d in file.definitions] == [
        False, True, False]
    assert file.definitions[0].references == 1
    assert file.definitions[1].references == 0
    assert [(i.line, i.kind) for i in file.issues] == [
        (4, "duplicate_definition"), (5, "unused_definition")]
    assert "first definition (line 3) wins" in file.issues[0].message


def test_empty_definition():
    file = extract_footnotes("Text.[^1]\n\n[^1]:\n\nAfter.\n")
    assert file.definitions[0].text == ""
    assert [i.kind for i in file.issues] == ["empty_definition"]
    # Still referenced, so not also unused; the reference resolves.
    assert file.references[0].status == "ok"


def test_empty_and_whitespace_labels():
    text = ("Empty.[^] Spaced.[^two words]\n\n"
            "[^]: No label.\n[^also spaced]: Nope.\n")
    file = extract_footnotes(text)
    assert [r.status for r in file.references] == [
        "invalid", "invalid"]
    kinds = [i.kind for i in file.issues]
    assert kinds.count("empty_label") == 2
    assert kinds.count("invalid_label") == 2
    # Invalid definitions never satisfy a reference or count unused.
    assert "unused_definition" not in kinds
    assert "undefined_reference" not in kinds


def test_code_frontmatter_comments_and_escapes_skipped():
    text = ("---\nname: x\ndescription: note [^fm]\n---\n\n"
            "Real.[^1] Escaped \\[^no] code `[^span]`.\n\n"
            "```\n[^fenced]: example\nText [^fenced]\n```\n\n"
            "<!-- [^comment] -->\n"
            "<!-- multi\n[^comment2]\n-->\n\n"
            "[^1]: The real note.\n")
    file = extract_footnotes(text)
    assert [r.label for r in file.references] == ["1"]
    assert [d.label for d in file.definitions] == ["1"]
    assert file.issues == []


def test_columns_and_multiple_references_per_line():
    file = extract_footnotes("ab [^x] cd [^y]\n\n[^x]: X.\n[^y]: Y.\n")
    assert [(r.label, r.line, r.column) for r in file.references] \
        == [("x", 1, 4), ("y", 1, 12)]


def test_no_footnotes_and_unclosed_bracket():
    file = extract_footnotes("Plain [text] and [^unclosed\n")
    assert file.references == []
    assert file.definitions == []
    assert file.issues == []


def test_build_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha", body="Claim.[^1]\n\n[^1]: Note.\n",
               files={"guide.md": "More.[^gone]\n"})
    make_skill(tmp_path, "beta", body="No notes here.\n")
    report = build_footnotes(tmp_path)
    assert isinstance(report, FootnotesReport)
    assert report.kind == "library"
    summary = report.summary
    assert summary["files"] == 3
    assert summary["references"] == 2
    assert summary["definitions"] == 1
    assert summary["ok"] == 1
    assert summary["undefined"] == 1
    assert summary["issues"] == 1
    assert summary["errors"] == 0
    assert report.any_issues
    # Footnotes never cross files: guide.md cannot use alpha's [^1]
    # and its [^gone] stays undefined.
    guide = [f for f in report.files
             if f.path == "alpha/guide.md"][0]
    assert guide.references[0].status == "undefined"

    single = build_footnotes(tmp_path / "alpha")
    assert single.kind == "skill"
    assert single.summary["files"] == 2


def test_build_single_file(tmp_path):
    doc = tmp_path / "doc.markdown"
    doc.write_text("Text.[^1]\n\n[^1]: Note.\n", encoding="utf-8")
    report = build_footnotes(doc)
    assert report.kind == "file"
    assert report.files[0].path == "doc.markdown"
    assert report.summary["ok"] == 1


def test_build_errors(tmp_path):
    with pytest.raises(SkillpackError):
        build_footnotes(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("hi", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_footnotes(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_footnotes(empty)


def test_symlinks_never_followed_and_caches_excluded(tmp_path):
    skill = make_skill(tmp_path, "alpha",
                       body="Claim.[^1]\n\n[^1]: Note.\n")
    outside = tmp_path / "outside.md"
    outside.write_text("Outside.[^x]\n", encoding="utf-8")
    os.symlink(outside, skill / "linked.md")
    cache = skill / "__pycache__"
    cache.mkdir()
    (cache / "cached.md").write_text("Cached.[^y]\n",
                                     encoding="utf-8")
    report = build_footnotes(skill)
    assert [f.path for f in report.files] == ["SKILL.md"]
    assert report.summary["references"] == 1
    with pytest.raises(SkillpackError):
        build_footnotes(skill / "linked.md")


def test_unreadable_file_is_error_not_failure(tmp_path):
    make_skill(tmp_path, "alpha", body="Claim.[^1]\n\n[^1]: Note.\n",
               files={"bad.md": b"\xff\xfe not utf-8 [^1]"})
    report = build_footnotes(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["ok"] == 1
    bad = [f for f in report.files if f.path == "bad.md"][0]
    assert bad.error


def test_render_and_json_shape(tmp_path):
    make_skill(tmp_path, "alpha",
               body="Claim.[^1] Missing.[^gone]\n\n[^1]: The note.\n"
                    "[^2]: Unused.\n")
    report = build_footnotes(tmp_path / "alpha")
    text = render_footnotes(report)
    assert "1 undefined" in text.splitlines()[0]
    assert "[^1] — definition line" in text
    assert "rendered as 1" in text
    assert "[unused]" in text
    assert "[^gone] — undefined" in text
    data = report.to_dict()
    assert data["kind"] == "skill"
    assert data["summary"]["references"] == 2
    file = data["files"][0]
    assert file["definitions"][0]["text"] == "The note."
    assert file["references"][0]["number"] == 1
    assert {i["kind"] for i in file["issues"]} == {
        "undefined_reference", "unused_definition"}
    json.dumps(data)  # serialisable


def test_write_atomic_refusals_and_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha",
                       body="Claim.[^1]\n\n[^1]: Note.\n")
    report = build_footnotes(skill)
    out = tmp_path / "deep" / "footnotes.txt"
    assert write_footnotes(report, out) == out
    assert "1 reference(s)" in out.read_text(encoding="utf-8")
    out.chmod(0o640)
    write_footnotes(report, out, as_json=True)
    assert json.loads(out.read_text(encoding="utf-8"))["kind"] \
        == "skill"
    assert out.stat().st_mode & 0o777 == 0o640
    with pytest.raises(SkillpackError):
        write_footnotes(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    os.symlink(out, link)
    with pytest.raises(SkillpackError):
        write_footnotes(report, link)


def test_cli_text_json_strict_and_output(tmp_path, capsys):
    skill = make_skill(tmp_path, "alpha",
                       body="Claim.[^gone]\n")
    assert main(["footnotes", str(skill)]) == 0
    out = capsys.readouterr().out
    assert "1 undefined" in out
    assert main(["footnotes", str(skill), "--strict"]) == 1
    capsys.readouterr()
    assert main(["footnotes", str(skill), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["undefined"] == 1
    dest = tmp_path / "report.txt"
    assert main(["footnotes", str(skill), "-o", str(dest)]) == 0
    assert "footnotes: 1 reference(s)" in capsys.readouterr().out
    assert dest.exists()
    assert main(["footnotes", str(tmp_path / "missing")]) == 1


def test_cli_clean_skill_passes_strict(tmp_path, capsys):
    skill = make_skill(tmp_path, "alpha",
                       body="Claim.[^1]\n\n[^1]: Note.\n")
    assert main(["footnotes", str(skill), "--strict"]) == 0
    assert "(no footnotes)" not in capsys.readouterr().out


def test_completion_includes_footnotes():
    for shell in ("bash", "zsh", "fish"):
        assert "footnotes" in generate_completion(shell)
