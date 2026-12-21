"""Tests for ``skillpack coverage`` completeness scoring (0.31.0).

Eight fixed items per skill (description, version, author,
tags, template, example, supporting-files, references), score
as percentage present, most-incomplete first, --strict/--min
exit gates, --json report.
"""

import json

import pytest

from skillpack import COVERAGE_CHECKS, SkillpackError, library_coverage
from skillpack.cli import main


def write(folder, frontmatter="", body="# Demo\n\nDo the thing.\n",
          files=()):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\n{frontmatter}---\n\n{body}",
        encoding="utf-8")
    for name in files:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("supporting\n", encoding="utf-8")
    return folder


FULL = ("description: Use when demoing. Does the thing.\n"
        "version: 1.2.0\nauthor: Ada\ntags: [demo, sample]\n")


def complete_skill(root, name="full"):
    return write(
        root / name, FULL,
        body="# Full\n\n## Example\n\nSee [sheet](sheet-template.md).\n",
        files=("sheet-template.md", "notes.md"))


def test_complete_skill_scores_100(tmp_path):
    complete_skill(tmp_path)
    report = library_coverage(tmp_path)
    assert len(report.skills) == 1
    skill = report.skills[0]
    assert skill.score == 100 and skill.complete
    assert skill.present == list(COVERAGE_CHECKS)
    assert skill.missing == []
    assert report.summary["complete"] == 1
    assert report.summary["mean_score"] == 100
    assert not report.any_incomplete


def test_bare_skill_missing_most_items(tmp_path):
    write(tmp_path / "bare",
          "description: Use when bare. Minimal.\n")
    skill = library_coverage(tmp_path).skills[0]
    assert skill.present == ["description"]
    assert skill.score == 12  # round(100/8)
    assert skill.missing == [c for c in COVERAGE_CHECKS
                             if c != "description"]


def test_example_heading_counts_without_example_file(tmp_path):
    write(tmp_path / "headed", FULL,
          body="# Headed\n\n## Worked example\n\nSteps.\n",
          files=("sheet-template.md",))
    skill = library_coverage(tmp_path).skills[0]
    assert "example" in skill.present
    assert "references" in skill.missing


def test_example_file_counts_without_heading(tmp_path):
    write(tmp_path / "filed", FULL, files=("example-run.md",))
    skill = library_coverage(tmp_path).skills[0]
    assert "example" in skill.present
    assert "template" in skill.missing
    assert "supporting-files" in skill.present


def test_block_tags_and_empty_tags(tmp_path):
    write(tmp_path / "tagged",
          "description: Use when tagged.\ntags:\n  - video\n  - audio\n")
    write(tmp_path / "untagged",
          "description: Use when untagged.\ntags: []\n")
    by_name = {s.name: s for s in library_coverage(tmp_path).skills}
    assert "tags" in by_name["tagged"].present
    assert "tags" in by_name["untagged"].missing


def test_caches_and_hidden_do_not_count_as_supporting(tmp_path):
    folder = write(tmp_path / "cached", FULL)
    cache = folder / "__pycache__"
    cache.mkdir()
    (cache / "x.pyc").write_bytes(b"\x00")
    skill = library_coverage(tmp_path).skills[0]
    assert "supporting-files" in skill.missing
    assert "template" in skill.missing


def test_sort_most_incomplete_first_and_summary(tmp_path):
    complete_skill(tmp_path)
    write(tmp_path / "bare", "description: Use when bare.\n")
    write(tmp_path / "mid", FULL, files=("sheet-template.md",))
    report = library_coverage(tmp_path)
    assert [s.name for s in report.skills] == ["bare", "mid", "full"]
    summary = report.summary
    assert summary["skills"] == 3
    assert summary["complete"] == 1
    assert summary["incomplete"] == 2
    assert summary["by_check"]["description"] == 3
    assert summary["by_check"]["template"] == 2
    assert summary["by_check"]["references"] == 1


def test_folders_without_skill_md_and_hidden_skipped(tmp_path):
    (tmp_path / "empty").mkdir()
    write(tmp_path / ".hidden", FULL)
    write(tmp_path / "real", FULL)
    report = library_coverage(tmp_path)
    assert [s.name for s in report.skills] == ["real"]


def test_broken_frontmatter_still_measured(tmp_path):
    folder = tmp_path / "broken"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "no frontmatter, but a [link](x.md) and\n\n## Example\n",
        encoding="utf-8")
    skill = library_coverage(tmp_path).skills[0]
    assert "description" in skill.missing
    assert "references" in skill.present
    assert "example" in skill.present


def test_missing_directory_raises(tmp_path):
    with pytest.raises(SkillpackError):
        library_coverage(tmp_path / "nope")


def test_empty_library_is_empty_report(tmp_path):
    report = library_coverage(tmp_path)
    assert report.skills == []
    assert report.summary["mean_score"] == 0
    assert main(["coverage", str(tmp_path)]) == 0


def test_cli_text_strict_and_min_gates(tmp_path, capsys):
    complete_skill(tmp_path)
    write(tmp_path / "bare", "description: Use when bare.\n")
    assert main(["coverage", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "bare  12% — missing:" in out
    assert "full  100% — complete" in out
    assert "coverage: 1 complete, 1 incomplete" in out
    assert "by check:" in out
    assert main(["coverage", str(tmp_path), "--strict"]) == 1
    capsys.readouterr()
    assert main(["coverage", str(tmp_path), "--min", "50"]) == 1
    capsys.readouterr()
    assert main(["coverage", str(tmp_path), "--min", "12"]) == 0


def test_cli_strict_passes_when_all_complete(tmp_path, capsys):
    complete_skill(tmp_path)
    assert main(["coverage", str(tmp_path), "--strict"]) == 0
    assert main(["coverage", str(tmp_path), "--min", "100"]) == 0


def test_cli_min_out_of_range_is_error(tmp_path):
    complete_skill(tmp_path)
    assert main(["coverage", str(tmp_path), "--min", "101"]) != 0


def test_cli_json_report(tmp_path, capsys):
    complete_skill(tmp_path)
    write(tmp_path / "bare", "description: Use when bare.\n")
    assert main(["coverage", str(tmp_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["checks"] == list(COVERAGE_CHECKS)
    assert data["summary"]["skills"] == 2
    assert data["skills"][0]["name"] == "bare"
    assert data["skills"][1]["complete"] is True
    assert main(["coverage", str(tmp_path), "--json",
                 "--strict"]) == 1
