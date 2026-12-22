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


def test_cache_only_folder_removed_whole(tmp_path):
    target = install(tmp_path)
    hollow = target / "hollow"
    (hollow / "__pycache__").mkdir(parents=True)
    (hollow / "__pycache__" / "x.pyc").write_bytes(b"12345")
    (hollow / ".DS_Store").write_bytes(b"123")
    report = prune_library(target)
    assert sorted(kinds(report)) == sorted([
        ("cache", "hollow/__pycache__"), ("cache", "hollow/.DS_Store"),
        ("empty-dir", "hollow")])
    assert report.total_bytes == 8
    assert not hollow.exists()
    assert (target / "alpha" / "SKILL.md").is_file()


def test_empty_subfolder_inside_skill_removed_skill_kept(tmp_path):
    target = install(tmp_path)
    (target / "alpha" / "templates" / "nested").mkdir(parents=True)
    (target / "alpha" / "examples").mkdir()
    (target / "alpha" / "examples" / "demo.md").write_text(
        "keep", encoding="utf-8")
    report = prune_library(target)
    assert kinds(report) == [("empty-dir", "alpha/templates")]
    assert not (target / "alpha" / "templates").exists()
    assert (target / "alpha" / "examples" / "demo.md").is_file()
    assert (target / "alpha" / "SKILL.md").is_file()


def test_hidden_folder_inside_skill_never_entered(tmp_path):
    target = install(tmp_path)
    git_cache = target / "alpha" / ".git" / "__pycache__"
    git_cache.mkdir(parents=True)
    (git_cache / "x.pyc").write_bytes(b"\x00")
    (target / "alpha" / ".hidden-empty").mkdir()
    report = prune_library(target)
    assert report.count == 0
    assert (git_cache / "x.pyc").is_file()
    assert (target / "alpha" / ".hidden-empty").is_dir()


def test_symlinked_cache_never_followed(tmp_path):
    target = install(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious.txt").write_text("keep", encoding="utf-8")
    (target / "alpha" / "__pycache__").symlink_to(outside)
    (target / "linked-skill").symlink_to(outside)
    report = prune_library(target)
    assert report.count == 0
    assert (outside / "precious.txt").is_file()
    assert (target / "alpha" / "__pycache__").is_symlink()


def test_new_junk_kinds_and_bytes(tmp_path):
    target = install(tmp_path)
    for name in (".mypy_cache", ".ruff_cache", ".pytest_cache"):
        folder = target / "alpha" / name
        folder.mkdir()
        (folder / "state").write_bytes(b"1234")
    (target / "alpha" / "Thumbs.db").write_bytes(b"12")
    (target / "alpha" / "stray.pyc").write_bytes(b"123")
    (target / "top.pyo").write_bytes(b"1")
    report = prune_library(target)
    assert report.summary == {"orphan-lock": 0, "empty-dir": 0,
                              "broken-symlink": 0, "cache": 6,
                              "total": 6}
    assert report.total_bytes == 4 * 3 + 2 + 3 + 1
    assert (target / "alpha" / "SKILL.md").is_file()


def test_summary_and_json_shape(tmp_path):
    target = install(tmp_path)
    shutil.rmtree(target / "alpha")
    (target / "hollow").mkdir()
    (target / ".DS_Store").write_bytes(b"12345")
    payload = prune_library(target, dry_run=True).to_dict()
    assert payload["dry_run"] is True
    assert payload["count"] == 3
    assert payload["total_bytes"] == 5
    assert payload["summary"] == {"orphan-lock": 1, "empty-dir": 1,
                                  "broken-symlink": 0, "cache": 1,
                                  "total": 3}
    assert all("bytes" in item for item in payload["items"])
    # Dry run wrote nothing.
    assert "alpha" in read_lock(target)
    assert (target / "hollow").is_dir()
    assert (target / ".DS_Store").is_file()


def test_cli_positional_dir_and_exit_codes(tmp_path, capsys):
    target = install(tmp_path)
    (target / "hollow").mkdir()
    assert main(["prune", str(target), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would prune: hollow" in out
    assert (target / "hollow").is_dir()

    # DIR and --target agreeing is fine; disagreeing is usage error 2.
    assert main(["prune", str(target), "--target", str(target),
                 "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["empty-dir"] == 1
    assert not (target / "hollow").exists()
    assert main(["prune", str(target), "--target",
                 str(tmp_path / "elsewhere")]) == 2
    assert "two different directories" in capsys.readouterr().err

    # Missing directory is an error (1), never a silent success.
    assert main(["prune", str(tmp_path / "nope")]) == 1
    assert "does not exist" in capsys.readouterr().err


def test_cli_reports_reclaimed_bytes(tmp_path, capsys):
    target = install(tmp_path)
    cache = target / "alpha" / "__pycache__"
    cache.mkdir()
    (cache / "x.pyc").write_bytes(b"x" * 2048)
    assert main(["prune", str(target), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would prune: alpha/__pycache__ (cache) (2.0 KiB)" in out
    assert "would be reclaimed" in out
    assert cache.is_dir()
