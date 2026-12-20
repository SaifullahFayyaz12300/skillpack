"""Tests for prune: remove unambiguous junk from a skills directory.

Prune deletes only what can never be a skill — orphan lockfile
entries, empty folders, broken symlinks, and caches. Anything with
real content (valid or invalid skill folders, stray files, working
symlinks, hidden folders) is left exactly as found.
"""

import json
import shutil

import pytest

from skillpack import SkillpackError, prune_library
from skillpack.cli import main
from skillpack.lockfile import read_lock, record_install


def install(tmp_path, name="alpha", target=None):
    source = tmp_path / "src" / name
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text(
        f"---\nname: {name}\n"
        "description: A useful demo skill for testing purposes.\n"
        "---\n\n# Demo\n", encoding="utf-8")
    target = target or (tmp_path / "installed")
    target.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target / name)
    record_install(target, name, str(source), "1.0.0")
    return target


def kinds(report):
    return [(item.kind, item.name) for item in report.items]


def test_clean_library_prunes_nothing(tmp_path):
    target = install(tmp_path)
    report = prune_library(target)
    assert report.count == 0
    assert (target / "alpha" / "SKILL.md").is_file()
    assert "alpha" in read_lock(target)


def test_orphan_lock_entry_removed(tmp_path):
    target = install(tmp_path)
    shutil.rmtree(target / "alpha")
    report = prune_library(target)
    assert kinds(report) == [("orphan-lock", "alpha")]
    assert read_lock(target) == {}


def test_empty_folders_removed_nested_too(tmp_path):
    target = install(tmp_path)
    (target / "hollow" / "inner" / "deep").mkdir(parents=True)
    report = prune_library(target)
    assert ("empty-dir", "hollow") in kinds(report)
    assert not (target / "hollow").exists()
    assert (target / "alpha").is_dir()


def test_folder_with_files_is_never_touched(tmp_path):
    target = install(tmp_path)
    broken = target / "not-a-skill"
    broken.mkdir()
    (broken / "notes.txt").write_text("keep me", encoding="utf-8")
    report = prune_library(target)
    assert report.count == 0
    assert (broken / "notes.txt").is_file()


def test_broken_symlink_removed_working_symlink_kept(tmp_path):
    target = install(tmp_path)
    (target / "dangling").symlink_to(target / "gone")
    (target / "linked").symlink_to(target / "alpha")
    report = prune_library(target)
    assert kinds(report) == [("broken-symlink", "dangling")]
    assert not (target / "dangling").is_symlink()
    assert (target / "linked").is_symlink()


def test_caches_removed_top_level_and_inside_skills(tmp_path):
    target = install(tmp_path)
    (target / "__pycache__").mkdir()
    (target / "__pycache__" / "x.pyc").write_bytes(b"\x00")
    (target / ".DS_Store").write_bytes(b"\x00")
    inside = target / "alpha" / "__pycache__"
    inside.mkdir()
    (inside / "y.pyc").write_bytes(b"\x00")
    (target / "alpha" / ".DS_Store").write_bytes(b"\x00")
    report = prune_library(target)
    assert sorted(kinds(report)) == sorted([
        ("cache", "__pycache__"), ("cache", ".DS_Store"),
        ("cache", "alpha/__pycache__"), ("cache", "alpha/.DS_Store"),
    ])
    assert not (target / "__pycache__").exists()
    assert not inside.exists()
    assert (target / "alpha" / "SKILL.md").is_file()


def test_hidden_and_stray_files_kept(tmp_path):
    target = install(tmp_path)
    (target / ".git").mkdir()
    (target / "README.md").write_text("hi", encoding="utf-8")
    (target / "stray.txt").write_text("hi", encoding="utf-8")
    report = prune_library(target)
    assert report.count == 0
    assert (target / ".git").is_dir()
    assert (target / "stray.txt").is_file()


def test_dry_run_reports_without_deleting(tmp_path):
    target = install(tmp_path)
    shutil.rmtree(target / "alpha")
    (target / "hollow").mkdir()
    report = prune_library(target, dry_run=True)
    assert report.dry_run
    assert sorted(kinds(report)) == [
        ("empty-dir", "hollow"), ("orphan-lock", "alpha")]
    assert (target / "hollow").is_dir()
    assert "alpha" in read_lock(target)


def test_missing_directory_raises(tmp_path):
    with pytest.raises(SkillpackError):
        prune_library(tmp_path / "nope")


def test_cli_prune_and_json(tmp_path, capsys):
    target = install(tmp_path)
    (target / "hollow").mkdir()
    assert main(["prune", "--target", str(target), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would prune: hollow" in out
    assert (target / "hollow").is_dir()

    assert main(["prune", "--target", str(target), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 1
    assert payload["items"][0]["kind"] == "empty-dir"
    assert not (target / "hollow").exists()

    assert main(["prune", "--target", str(target)]) == 0
    assert "nothing to prune" in capsys.readouterr().out
