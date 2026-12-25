"""Tests for ``skillpack dupfiles`` duplicate file contents (0.44.0)."""

import hashlib
import json
import os

import pytest

from skillpack import (DupFilesReport, DuplicateFileGroup, SkillpackError,
                       find_duplicate_files, generate_completion,
                       render_dupfiles)
from skillpack import dupfiles as dupfiles_module
from skillpack.cli import main


def make_skill(root, name="alpha", files=None):
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: A test skill. Use when testing.\n"
        f"---\n\n# {name}\n", encoding="utf-8")
    for rel, content in (files or {}).items():
        target = d / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return d


def test_identical_files_grouped_with_wasted_bytes(tmp_path):
    make_skill(tmp_path, "alpha", {"template.md": "same text\n",
                                   "unique.txt": "only here, longer\n"})
    make_skill(tmp_path, "beta", {"copy.md": "same text\n",
                                  "nested/deep.md": "same text\n"})
    report = find_duplicate_files(tmp_path)
    assert isinstance(report, DupFilesReport)
    assert report.kind == "library"
    assert len(report.groups) == 1
    group = report.groups[0]
    assert isinstance(group, DuplicateFileGroup)
    assert group.paths == ["alpha/template.md", "beta/copy.md",
                           "beta/nested/deep.md"]
    assert group.size == len("same text\n")
    assert group.copies == 3 and group.redundant_copies == 2
    assert group.wasted_bytes == 2 * len("same text\n")
    assert group.sha256 == hashlib.sha256(b"same text\n").hexdigest()
    summary = report.summary
    assert summary["groups"] == 1
    assert summary["duplicate_files"] == 3
    assert summary["redundant_copies"] == 2
    assert summary["wasted_bytes"] == group.wasted_bytes
    assert summary["errors"] == 0
    assert report.any_duplicates


def test_same_size_different_content_not_grouped(tmp_path):
    make_skill(tmp_path, "alpha", {"a.txt": "aaaa", "b.txt": "bbbb"})
    report = find_duplicate_files(tmp_path / "alpha")
    assert report.kind == "skill"
    assert report.groups == []
    assert not report.any_duplicates
    # Same size, so both were hashed before being told apart.
    assert report.files_hashed == 2


def test_unique_size_files_are_never_hashed(tmp_path, monkeypatch):
    make_skill(tmp_path, "alpha", {"a.txt": "a", "b.txt": "bb",
                                   "c.txt": "ccc"})
    hashed = []
    real = dupfiles_module._hash_file

    def spy(candidate):
        hashed.append(candidate.label)
        return real(candidate)

    monkeypatch.setattr(dupfiles_module, "_hash_file", spy)
    report = find_duplicate_files(tmp_path / "alpha")
    # SKILL.md has a unique size too: nothing needed hashing at all.
    assert hashed == []
    assert report.files_hashed == 0
    assert report.files_scanned == 4


def test_empty_files_group_with_zero_waste(tmp_path):
    make_skill(tmp_path, "alpha", {"empty1.txt": "", "sub/empty2.txt": ""})
    report = find_duplicate_files(tmp_path / "alpha")
    assert len(report.groups) == 1
    group = report.groups[0]
    assert group.size == 0 and group.wasted_bytes == 0
    assert group.sha256 == hashlib.sha256(b"").hexdigest()


def test_binary_files_and_group_ordering_by_waste(tmp_path):
    make_skill(tmp_path, "alpha", {
        "small1.bin": b"\x00\x01", "small2.bin": b"\x00\x01",
        "big1.bin": b"x" * 100, "big2.bin": b"x" * 100,
        "big3.bin": b"x" * 100,
    })
    report = find_duplicate_files(tmp_path / "alpha")
    assert [g.size for g in report.groups] == [100, 2]
    assert report.groups[0].wasted_bytes == 200
    assert report.summary["wasted_bytes"] == 202


def test_caches_excluded(tmp_path):
    skill = make_skill(tmp_path, "alpha", {"real.txt": "dup\n"})
    for rel in ("__pycache__/real.txt", ".pytest_cache/real.txt",
                ".mypy_cache/real.txt", ".ruff_cache/real.txt",
                ".git/real.txt"):
        target = skill / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("dup\n", encoding="utf-8")
    (skill / ".DS_Store").write_text("dup\n", encoding="utf-8")
    (skill / "Thumbs.db").write_text("dup\n", encoding="utf-8")
    (skill / "mod.pyc").write_text("dup\n", encoding="utf-8")
    report = find_duplicate_files(skill)
    assert report.groups == []
    assert report.files_scanned == 2  # SKILL.md + real.txt


def test_symlinks_never_followed(tmp_path):
    skill = make_skill(tmp_path, "alpha", {"real.txt": "dup content\n"})
    outside = tmp_path / "outside.txt"
    outside.write_text("dup content\n", encoding="utf-8")
    try:
        (skill / "link.txt").symlink_to(outside)
        (skill / "linkdir").symlink_to(skill, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    report = find_duplicate_files(skill)
    assert report.groups == []
    assert report.skipped_symlinks == 2
    assert "2 symlink(s) skipped" in render_dupfiles(report)
    with pytest.raises(SkillpackError, match="symlink"):
        find_duplicate_files(skill / "linkdir")


def test_hard_links_waste_nothing(tmp_path):
    skill = make_skill(tmp_path, "alpha", {"orig.txt": "linked\n"})
    try:
        os.link(skill / "orig.txt", skill / "hard.txt")
    except (OSError, NotImplementedError):
        pytest.skip("hard links not available")
    report = find_duplicate_files(skill)
    assert len(report.groups) == 1
    group = report.groups[0]
    assert group.copies == 2
    assert group.distinct_inodes == 1
    assert group.wasted_bytes == 0
    assert "hard-linked" in render_dupfiles(report)


def test_read_error_reported_not_fatal(tmp_path, monkeypatch):
    make_skill(tmp_path, "alpha", {"a.txt": "same\n", "b.txt": "same\n",
                                   "c.txt": "same\n"})
    real = dupfiles_module._hash_file

    def flaky(candidate):
        if candidate.label.endswith("b.txt"):
            raise OSError("permission denied")
        return real(candidate)

    monkeypatch.setattr(dupfiles_module, "_hash_file", flaky)
    report = find_duplicate_files(tmp_path / "alpha")
    assert len(report.groups) == 1
    assert report.groups[0].paths == ["alpha/a.txt", "alpha/c.txt"] or \
        report.groups[0].paths == ["a.txt", "c.txt"]
    assert report.summary["errors"] == 1
    assert report.errors[0]["path"].endswith("b.txt")
    assert main(["dupfiles", str(tmp_path / "alpha")]) == 1


def test_size_change_during_hash_is_an_error(tmp_path, monkeypatch):
    skill = make_skill(tmp_path, "alpha", {"a.txt": "same\n",
                                           "b.txt": "same\n"})
    candidate = dupfiles_module._Candidate(
        path=skill / "a.txt", label="a.txt", size=999, inode=(0, 0))
    with pytest.raises(OSError, match="size changed"):
        dupfiles_module._hash_file(candidate)


def test_bad_paths_refused(tmp_path):
    make_skill(tmp_path, "alpha")
    with pytest.raises(SkillpackError, match="no such"):
        find_duplicate_files(tmp_path / "missing")
    plain = tmp_path / "plain.txt"
    plain.write_text("x", encoding="utf-8")
    with pytest.raises(SkillpackError, match="not a skill or library"):
        find_duplicate_files(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError, match="no SKILL.md"):
        find_duplicate_files(empty)
    assert main(["dupfiles", str(tmp_path / "missing")]) == 1


def test_no_files_to_scan_refused(tmp_path):
    skill = tmp_path / "alpha"
    skill.mkdir()
    real = tmp_path / "real-skill.md"
    real.write_text("# x\n", encoding="utf-8")
    try:
        (skill / "SKILL.md").symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    with pytest.raises(SkillpackError, match="no files to scan"):
        find_duplicate_files(skill)


def test_cli_text_strict_and_default_path(tmp_path, monkeypatch, capsys):
    make_skill(tmp_path, "alpha", {"a.txt": "dup\n", "b.txt": "dup\n"})
    assert main(["dupfiles", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "1 duplicate group(s)" in out
    assert "alpha/a.txt" in out and "alpha/b.txt" in out
    assert "sha256:" in out
    assert main(["dupfiles", str(tmp_path), "--strict"]) == 1
    capsys.readouterr()
    monkeypatch.chdir(tmp_path)
    assert main(["dupfiles"]) == 0
    assert "(library)" in capsys.readouterr().out


def test_cli_no_duplicates_strict_passes(tmp_path, capsys):
    make_skill(tmp_path, "alpha", {"a.txt": "one\n", "b.txt": "two!!\n"})
    assert main(["dupfiles", str(tmp_path), "--strict"]) == 0
    assert "(no duplicate file contents)" in capsys.readouterr().out


def test_cli_json_shape(tmp_path, capsys):
    make_skill(tmp_path, "alpha", {"a.txt": "dup\n", "b.txt": "dup\n"})
    assert main(["dupfiles", str(tmp_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["kind"] == "library"
    assert data["path"] == str(tmp_path)
    assert set(data) == {"path", "kind", "summary", "groups", "errors"}
    assert data["summary"]["wasted_bytes"] == len("dup\n")
    group = data["groups"][0]
    assert group["paths"] == ["alpha/a.txt", "alpha/b.txt"]
    assert group["copies"] == 2 and group["redundant_copies"] == 1
    assert group["distinct_inodes"] == 2
    assert len(group["sha256"]) == 64
    assert data["errors"] == []
    # --strict with --json still signals via the exit code.
    assert main(["dupfiles", str(tmp_path), "--json", "--strict"]) == 1


def test_render_and_to_dict_round_trip(tmp_path):
    make_skill(tmp_path, "alpha", {"a.txt": "dup\n"})
    report = find_duplicate_files(tmp_path / "alpha")
    text = render_dupfiles(report)
    assert text.startswith(f"{tmp_path / 'alpha'} (skill): ")
    assert text.endswith("\n")
    assert report.to_dict()["groups"] == []


def test_completion_covers_dupfiles():
    for shell in ("bash", "zsh", "fish"):
        assert "dupfiles" in generate_completion(shell)
