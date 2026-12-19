import json

import pytest
from conftest import write_skill

from skillpack import (SkillpackError, freeze_library, read_freeze,
                       restore_freeze, write_freeze)
from skillpack.cli import main
from skillpack.lockfile import read_lock


def install(tmp_path, name="demo", target_name="installed"):
    source = write_skill(tmp_path / "src" / name)
    target = tmp_path / target_name
    assert main(["install", str(source), "--target", str(target)]) == 0
    return source, target


def test_freeze_records_name_source_version(tmp_path, capsys):
    source, target = install(tmp_path)
    capsys.readouterr()
    report = freeze_library(target)
    assert [e.name for e in report.entries] == ["demo"]
    assert report.entries[0].source == str(source.resolve())
    assert report.unrecorded == []
    assert report.to_dict()["format"] == 1


def test_freeze_names_unrecorded_folders(tmp_path, capsys):
    _, target = install(tmp_path)
    write_skill(target / "hand-copied")
    capsys.readouterr()
    report = freeze_library(target)
    assert report.unrecorded == ["hand-copied"]
    assert [e.name for e in report.entries] == ["demo"]
    out_file = tmp_path / "freeze.json"
    assert main(["freeze", "--target", str(target),
                 "--output", str(out_file)]) == 0
    captured = capsys.readouterr()
    assert "hand-copied" in captured.err
    assert "froze 1 skill(s)" in captured.out


def test_freeze_stdout_is_pipeable_json(tmp_path, capsys):
    _, target = install(tmp_path)
    capsys.readouterr()
    assert main(["freeze", "--target", str(target)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["skills"][0]["name"] == "demo"


def test_freeze_empty_library_exits_1(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["freeze", "--target", str(empty)]) == 1
    assert json.loads(capsys.readouterr().out)["skills"] == []


def test_write_freeze_refuses_clobber(tmp_path, capsys):
    _, target = install(tmp_path)
    capsys.readouterr()
    out_file = tmp_path / "freeze.json"
    write_freeze(freeze_library(target), out_file)
    with pytest.raises(SkillpackError, match="already exists"):
        write_freeze(freeze_library(target), out_file)
    write_freeze(freeze_library(target), out_file, force=True)
    assert [e.name for e in read_freeze(out_file)] == ["demo"]


def test_read_freeze_rejects_malformed(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    with pytest.raises(SkillpackError, match="not valid JSON"):
        read_freeze(bad)
    bad.write_text(json.dumps({"format": 99, "skills": []}),
                   encoding="utf-8")
    with pytest.raises(SkillpackError, match="unexpected shape"):
        read_freeze(bad)
    bad.write_text(json.dumps({"format": 1, "skills": [
        {"name": "a", "source": "x"}, {"name": "a", "source": "y"}]}),
        encoding="utf-8")
    with pytest.raises(SkillpackError, match="twice"):
        read_freeze(bad)
    with pytest.raises(SkillpackError, match="cannot read"):
        read_freeze(tmp_path / "missing.json")


def test_restore_round_trip_to_new_directory(tmp_path, capsys):
    _, target = install(tmp_path)
    install(tmp_path, name="second")
    capsys.readouterr()
    out_file = tmp_path / "freeze.json"
    write_freeze(freeze_library(target), out_file)
    fresh = tmp_path / "fresh"
    assert main(["restore", str(out_file), "--target", str(fresh)]) == 0
    out = capsys.readouterr().out
    assert "2 installed" in out
    assert (fresh / "demo" / "SKILL.md").is_file()
    assert (fresh / "second" / "SKILL.md").is_file()
    # Restored installs are recorded, with hashes, like manual installs.
    entry = read_lock(fresh)["demo"]
    assert entry.files and "SKILL.md" in entry.files


def test_restore_skips_existing_unless_force(tmp_path, capsys):
    _, target = install(tmp_path)
    capsys.readouterr()
    out_file = tmp_path / "freeze.json"
    write_freeze(freeze_library(target), out_file)
    report = restore_freeze(out_file, target)
    assert [e.status for e in report.entries] == ["skipped-exists"]
    assert report.failures == 0
    report = restore_freeze(out_file, target, force=True)
    assert [e.status for e in report.entries] == ["installed"]


def test_restore_dry_run_writes_nothing(tmp_path, capsys):
    _, target = install(tmp_path)
    capsys.readouterr()
    out_file = tmp_path / "freeze.json"
    write_freeze(freeze_library(target), out_file)
    fresh = tmp_path / "fresh"
    assert main(["restore", str(out_file), "--target", str(fresh),
                 "--dry-run", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["dry_run"] is True
    assert data["skills"][0]["status"] == "ready"
    assert not fresh.exists()


def test_restore_one_dead_source_does_not_block_rest(tmp_path, capsys):
    _, target = install(tmp_path)
    install(tmp_path, name="second")
    capsys.readouterr()
    out_file = tmp_path / "freeze.json"
    data = freeze_library(target).to_dict()
    data["skills"][0]["source"] = str(tmp_path / "gone")
    out_file.write_text(json.dumps(data), encoding="utf-8")
    fresh = tmp_path / "fresh"
    assert main(["restore", str(out_file), "--target", str(fresh)]) == 1
    out = capsys.readouterr().out
    assert "FAILED" in out and "1 installed" in out
    assert (fresh / "second" / "SKILL.md").is_file()


def test_restore_refuses_renamed_source(tmp_path, capsys):
    source, target = install(tmp_path)
    capsys.readouterr()
    out_file = tmp_path / "freeze.json"
    write_freeze(freeze_library(target), out_file)
    # The source folder now declares a different skill.
    write_skill(source, name="renamed")
    fresh = tmp_path / "fresh"
    report = restore_freeze(out_file, fresh)
    assert report.entries[0].status == "failed"
    assert "different skill" in report.entries[0].detail
    assert not (fresh / "renamed").exists()
    assert not (fresh / "demo").exists()
