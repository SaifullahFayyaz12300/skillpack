"""Tests for ``skillpack index`` Markdown library index (0.33.0).

One deterministic README table: name, description, version,
author, recorded source, status; invalid skills shown with
errors, pipes/newlines escaped, sorted, stdout without -o and
nothing written, --json for tooling.
"""

import json

import pytest

from skillpack import (DEFAULT_INDEX_TITLE, SkillpackError,
                       build_skill_index, record_install,
                       render_skill_index, write_skill_index)
from skillpack.cli import main


def write(folder, frontmatter="", body="# Demo\n\nDo the thing well.\n"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\n{frontmatter}---\n\n{body}",
        encoding="utf-8")
    return folder


FULL = ("description: Use when demoing. Does the thing.\n"
        "version: 1.2.0\nauthor: Ada\ntags: [demo, sample]\n")


def test_index_lists_skill_details_and_source(tmp_path):
    write(tmp_path / "alpha", FULL)
    record_install(tmp_path, "alpha", "github:ada/pack/skills/alpha",
                   "1.2.0")
    report = build_skill_index(tmp_path)
    assert report.title == DEFAULT_INDEX_TITLE
    assert report.summary == {"skills": 1, "valid": 1, "invalid": 0}
    entry = report.skills[0]
    assert entry.name == "alpha" and entry.ok and entry.status == "valid"
    assert entry.version == "1.2.0" and entry.author == "Ada"
    assert entry.source == "github:ada/pack/skills/alpha"
    page = report.to_markdown()
    assert page.startswith("# Skills\n")
    assert "1 skill(s): 1 valid, 0 invalid." in page
    assert ("| Name | Description | Version | Author | Source | "
            "Status |") in page
    assert ("| alpha | Use when demoing. Does the thing. | 1.2.0 | "
            "Ada | github:ada/pack/skills/alpha | valid |") in page
    # No local path or timestamp: safe to commit as a README.
    assert str(tmp_path) not in page


def test_missing_values_render_as_em_dash(tmp_path):
    write(tmp_path / "alpha",
          "description: Use when demoing. Does the thing.\n")
    page = render_skill_index(tmp_path)
    assert "| alpha | Use when demoing. Does the thing. | — | — | — |" \
        in page


def test_sorted_and_deterministic(tmp_path):
    for name in ("zebra", "Alpha", "middle"):
        write(tmp_path / name,
              "description: Use when demoing. Does the thing.\n")
    first = render_skill_index(tmp_path)
    assert first == render_skill_index(tmp_path)
    rows = [line.split("|")[1].strip() for line in first.splitlines()
            if line.startswith("| ")][2:]
    assert rows == ["Alpha", "middle", "zebra"]


def test_pipes_newlines_and_markup_are_escaped(tmp_path):
    write(tmp_path / "alpha",
          "description: Use a | b, `code`, [link](x) and \\\\ slash "
          "when demoing things.\n"
          "version: 1.0.0\nauthor: Ada | Bob\n")
    record_install(tmp_path, "alpha", "local|source", "1.0.0")
    page = render_skill_index(tmp_path)
    row = [line for line in page.splitlines()
           if line.startswith("| alpha")][0]
    assert "a \\| b" in row
    assert "\\`code\\`" in row
    assert "\\[link\\](x)" in row
    assert "Ada \\| Bob" in row
    assert "local\\|source" in row
    # Exactly the six columns survive: 7 unescaped pipes.
    assert row.replace("\\|", "").count("|") == 7
    # A newline inside a value collapses instead of ending the row.
    report = build_skill_index(tmp_path)
    report.skills[0].description = "line one\nline two\r\nline three"
    row = report.skills[0].to_row()
    assert "\n" not in row and "line one line two line three" in row


def test_invalid_skill_shown_with_errors(tmp_path):
    write(tmp_path / "alpha", FULL)
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "SKILL.md").write_text("no frontmatter here\n",
                                     encoding="utf-8")
    report = build_skill_index(tmp_path)
    assert report.summary == {"skills": 2, "valid": 1, "invalid": 1}
    page = report.to_markdown()
    row = [line for line in page.splitlines()
           if line.startswith("| broken")][0]
    assert "invalid:" in row
    entry = [s for s in report.skills if s.name == "broken"][0]
    assert not entry.ok and entry.errors
    for error in entry.errors:
        assert error.split("|")[0].strip()[:20] in row


def test_warnings_noted_in_status(tmp_path):
    write(tmp_path / "alpha",
          "description: Use when demoing. Does the thing.\n"
          "bogus-field: surprise\n")
    page = render_skill_index(tmp_path)
    assert "valid (1 warning(s))" in page


def test_empty_library_and_hidden_folders(tmp_path):
    write(tmp_path / ".hidden", FULL)
    report = build_skill_index(tmp_path)
    assert report.summary == {"skills": 0, "valid": 0, "invalid": 0}
    page = report.to_markdown()
    assert "0 skill(s): 0 valid, 0 invalid." in page
    assert "_No skills found in this library yet._" in page
    assert ".hidden" not in page


def test_missing_directory_raises(tmp_path):
    with pytest.raises(SkillpackError):
        build_skill_index(tmp_path / "nope")
    assert main(["index", str(tmp_path / "nope")]) == 1


def test_custom_title(tmp_path):
    write(tmp_path / "alpha", FULL)
    page = render_skill_index(tmp_path, title="Team\nSkills")
    assert page.startswith("# Team Skills\n")


def test_cli_stdout_writes_nothing(tmp_path, capsys):
    write(tmp_path / "alpha", FULL)
    before = sorted(p.name for p in tmp_path.iterdir())
    assert main(["index", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Skills\n")
    assert "| alpha |" in out
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_cli_output_file_creates_parents(tmp_path, capsys):
    library = tmp_path / "library"
    write(library / "alpha", FULL)
    write(library / "broken", "description: short\n")
    destination = tmp_path / "docs" / "INDEX.md"
    assert main(["index", str(library), "-o", str(destination)]) == 0
    out = capsys.readouterr().out
    assert "index: 2 skill(s) (1 valid, 1 invalid)" in out
    assert str(destination) in out
    text = destination.read_text(encoding="utf-8")
    assert "| alpha |" in text and "| broken |" in text
    # Regenerating overwrites with the identical bytes.
    assert main(["index", str(library), "-o", str(destination)]) == 0
    assert destination.read_text(encoding="utf-8") == text


def test_write_skill_index_returns_path(tmp_path):
    write(tmp_path / "alpha", FULL)
    destination = write_skill_index(tmp_path, tmp_path / "out" / "i.md",
                                    title="Mine")
    assert destination == tmp_path / "out" / "i.md"
    assert destination.read_text(encoding="utf-8").startswith("# Mine\n")


def test_cli_json_stdout(tmp_path, capsys):
    write(tmp_path / "alpha", FULL)
    record_install(tmp_path, "alpha", "github:ada/pack/skills/alpha",
                   "1.2.0")
    assert main(["index", str(tmp_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["directory"] == str(tmp_path)
    assert data["title"] == DEFAULT_INDEX_TITLE
    assert data["summary"] == {"skills": 1, "valid": 1, "invalid": 0}
    skill = data["skills"][0]
    assert skill["name"] == "alpha" and skill["ok"] is True
    assert skill["status"] == "valid" and skill["errors"] == []
    assert skill["source"] == "github:ada/pack/skills/alpha"
    assert skill["version"] == "1.2.0" and skill["author"] == "Ada"


def test_cli_json_to_output_file(tmp_path, capsys):
    write(tmp_path / "alpha", FULL)
    destination = tmp_path / "index.json"
    assert main(["index", str(tmp_path), "--json",
                 "-o", str(destination)]) == 0
    out = capsys.readouterr().out
    assert "index: 1 skill(s) (1 valid, 0 invalid)" in out
    data = json.loads(destination.read_text(encoding="utf-8"))
    assert data["skills"][0]["name"] == "alpha"


def test_cli_default_directory_from_env(tmp_path, monkeypatch, capsys):
    write(tmp_path / "alpha", FULL)
    monkeypatch.setenv("SKILLPACK_SKILLS_DIR", str(tmp_path))
    assert main(["index"]) == 0
    assert "| alpha |" in capsys.readouterr().out
