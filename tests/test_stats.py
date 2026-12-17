"""Tests for `skillpack stats` / library_stats."""

import json

import pytest

from skillpack import SkillpackError, library_stats, record_install
from skillpack.cli import main


def _versioned(folder, version="1.2.0", author=None):
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    extra = f"version: {version}\n"
    if author:
        extra += f"author: {author}\n"
    (folder / "SKILL.md").write_text(
        text.replace("---\n\n", extra + "---\n\n", 1), encoding="utf-8")
    return folder


def test_empty_directory(tmp_path):
    stats = library_stats(tmp_path)
    assert stats.skills == []
    assert stats.largest is None and stats.longest is None
    assert stats.summary["skills"] == 0
    assert stats.summary["bytes"] == 0
    assert stats.to_dict()["orphan_lock_entries"] == []


def test_missing_directory_raises(tmp_path):
    with pytest.raises(SkillpackError):
        library_stats(tmp_path / "nope")


def test_counts_sizes_and_words(make_skill, tmp_path):
    demo = make_skill("demo")
    (demo / "template.md").write_text("x" * 100, encoding="utf-8")
    nested = demo / "examples"
    nested.mkdir()
    (nested / "a.txt").write_text("hello world\n", encoding="utf-8")
    stats = library_stats(tmp_path)
    (skill,) = stats.skills
    assert skill.ok and skill.name == "demo"
    assert skill.files == 3
    assert skill.supporting_files == 2
    skill_md = (demo / "SKILL.md").read_bytes()
    assert skill.bytes == len(skill_md) + 100 + 12
    assert skill.skill_md_words == len(skill_md.decode().split())
    assert skill.skill_md_lines == len(skill_md.decode().splitlines())
    assert stats.summary["files"] == 3
    assert stats.summary["valid"] == 1


def test_caches_excluded(make_skill, tmp_path):
    demo = make_skill("demo")
    cache = demo / "__pycache__"
    cache.mkdir()
    (cache / "x.pyc").write_bytes(b"0" * 500)
    (demo / ".DS_Store").write_bytes(b"0" * 50)
    (demo / "stray.pyc").write_bytes(b"0" * 50)
    (skill,) = library_stats(tmp_path).skills
    assert skill.files == 1
    assert skill.bytes == (demo / "SKILL.md").stat().st_size


def test_version_author_and_source_coverage(make_skill, tmp_path):
    _versioned(make_skill("alpha"), author="Ada")
    _versioned(make_skill("beta"))
    make_skill("gamma")
    record_install(tmp_path, "alpha", "github:ada/pack/skills/alpha", "1.2.0")
    record_install(tmp_path, "beta", "/home/ada/skills/beta", "1.2.0")
    stats = library_stats(tmp_path)
    summary = stats.summary
    assert summary["with_version"] == 2
    assert summary["with_author"] == 1
    assert summary["recorded"] == 2
    assert summary["unrecorded"] == 1
    assert summary["sources"] == {"github": 1, "local": 1, "unrecorded": 1}
    by_name = {s.name: s for s in stats.skills}
    assert by_name["alpha"].source_kind == "github"
    assert by_name["gamma"].source is None


def test_archive_source_kind(make_skill, tmp_path):
    make_skill("demo")
    record_install(tmp_path, "demo", "/tmp/demo.skillpack.zip", None)
    (skill,) = library_stats(tmp_path).skills
    assert skill.source_kind == "archive"


def test_invalid_folder_measured_with_errors(make_skill, tmp_path):
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "notes.txt").write_text("no skill here", encoding="utf-8")
    make_skill("fine")
    stats = library_stats(tmp_path)
    assert stats.summary["invalid"] == 1
    by_name = {s.name: s for s in stats.skills}
    assert not by_name["broken"].ok
    assert by_name["broken"].errors
    assert by_name["broken"].files == 1
    assert by_name["broken"].skill_md_words == 0
    assert by_name["broken"].supporting_files == 0


def test_orphan_lock_entries_named(make_skill, tmp_path):
    make_skill("present")
    record_install(tmp_path, "present", "github:ada/pack/skills/present", None)
    record_install(tmp_path, "gone", "github:ada/pack/skills/gone", None)
    stats = library_stats(tmp_path)
    assert stats.orphan_lock_entries == ["gone"]
    assert stats.summary["orphan_lock_entries"] == 1


def test_sort_by_size_and_words(make_skill, tmp_path):
    small = make_skill("aaa-small")
    big = make_skill("zzz-big", body="# Big\n\n" + "word " * 200 + "\n")
    (big / "blob.bin").write_bytes(b"0" * 5000)
    assert [s.name for s in library_stats(tmp_path).skills] == [
        "aaa-small", "zzz-big"]
    assert [s.name for s in library_stats(tmp_path, sort="size").skills][0] \
        == "zzz-big"
    assert [s.name for s in library_stats(tmp_path, sort="words").skills][0] \
        == "zzz-big"
    stats = library_stats(tmp_path)
    assert stats.largest.name == "zzz-big"
    assert stats.longest.name == "zzz-big"
    assert small.exists()


def test_unknown_sort_rejected(tmp_path):
    with pytest.raises(ValueError):
        library_stats(tmp_path, sort="newest")


def test_cli_stats_text_and_json(make_skill, tmp_path, capsys):
    _versioned(make_skill("demo"), author="Ada")
    record_install(tmp_path, "gone", "github:ada/pack/skills/gone", None)
    assert main(["stats", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "demo v1.2.0" in out
    assert "stats: 1 skill(s) (1 valid, 0 invalid)" in out
    assert "gone: lockfile entry with no folder" in out
    assert main(["stats", str(tmp_path), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["skills"] == 1
    assert report["skills"][0]["author"] == "Ada"
    assert report["orphan_lock_entries"] == ["gone"]


def test_cli_stats_empty(tmp_path, capsys):
    assert main(["stats", str(tmp_path)]) == 0
    assert "no skills found" in capsys.readouterr().out
