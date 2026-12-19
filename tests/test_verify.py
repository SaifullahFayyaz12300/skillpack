import json

import pytest
from conftest import write_skill

from skillpack import SkillpackError, verify_library
from skillpack.cli import main
from skillpack.lockfile import hash_skill_files, read_lock, record_install


def install(tmp_path, name="demo", extra=None):
    source = write_skill(tmp_path / "src" / name)
    if extra:
        (source / extra).write_text("supporting\n", encoding="utf-8")
    target = tmp_path / "installed"
    assert main(["install", str(source), "--target", str(target)]) == 0
    return source, target


def test_install_records_file_hashes(tmp_path, capsys):
    _, target = install(tmp_path, extra="notes.md")
    capsys.readouterr()
    entry = read_lock(target)["demo"]
    assert entry.files is not None
    assert set(entry.files) == {"SKILL.md", "notes.md"}
    assert entry.files == hash_skill_files(target / "demo")


def test_verify_ok_after_install(tmp_path, capsys):
    _, target = install(tmp_path)
    capsys.readouterr()
    report = verify_library(target)
    assert [e.status for e in report.entries] == ["ok"]
    assert main(["verify", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "OK" in out and "1 ok" in out


def test_verify_names_changed_added_removed(tmp_path, capsys):
    _, target = install(tmp_path, extra="notes.md")
    capsys.readouterr()
    folder = target / "demo"
    (folder / "SKILL.md").write_text(
        (folder / "SKILL.md").read_text() + "\nhand edit\n")
    (folder / "notes.md").unlink()
    (folder / "extra.txt").write_text("dropped in\n")
    report = verify_library(target)
    entry = report.entries[0]
    assert entry.status == "modified"
    assert entry.changed == ["SKILL.md"]
    assert entry.removed == ["notes.md"]
    assert entry.added == ["extra.txt"]
    assert main(["verify", "--target", str(target)]) == 1
    out = capsys.readouterr().out
    assert "MODIFIED" in out and "changed: SKILL.md" in out
    assert "update demo --force" in out


def test_verify_ignores_caches(tmp_path, capsys):
    _, target = install(tmp_path)
    capsys.readouterr()
    cache = target / "demo" / "__pycache__"
    cache.mkdir()
    (cache / "x.cpython-312.pyc").write_bytes(b"bytecode")
    (target / "demo" / ".DS_Store").write_bytes(b"junk")
    assert verify_library(target).entries[0].status == "ok"


def test_verify_missing_and_unrecorded_and_no_baseline(tmp_path, capsys):
    _, target = install(tmp_path)
    capsys.readouterr()
    record_install(target, "ghost", "github:alice/pack/skills/ghost")
    write_skill(target / "handmade")
    # Legacy entry: strip the hashes back out of the lockfile.
    data = json.loads((target / ".skillpack-lock.json").read_text())
    for item in data["skills"]:
        if item["name"] == "demo":
            item.pop("files", None)
    (target / ".skillpack-lock.json").write_text(json.dumps(data))
    report = verify_library(target)
    by_name = {e.name: e.status for e in report.entries}
    assert by_name == {"demo": "no-baseline", "ghost": "missing",
                       "handmade": "unrecorded"}
    # Missing fails the check; no-baseline/unrecorded alone would not.
    assert main(["verify", "demo", "handmade",
                 "--target", str(target)]) == 0
    capsys.readouterr()
    assert main(["verify", "--target", str(target)]) == 1


def test_verify_named_unknown_is_error(tmp_path):
    with pytest.raises(SkillpackError, match="not installed"):
        verify_library(tmp_path, names=["nope"])


def test_verify_json(tmp_path, capsys):
    _, target = install(tmp_path)
    capsys.readouterr()
    assert main(["verify", "--target", str(target), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["ok"] == 1
    assert data["entries"][0]["status"] == "ok"


def test_update_force_restores_and_rebaselines(tmp_path, capsys):
    _, target = install(tmp_path)
    capsys.readouterr()
    folder = target / "demo"
    (folder / "SKILL.md").write_text(
        (folder / "SKILL.md").read_text() + "\nhand edit\n")
    assert verify_library(target).entries[0].status == "modified"
    assert main(["update", "demo", "--force",
                 "--target", str(target)]) == 0
    capsys.readouterr()
    assert verify_library(target).entries[0].status == "ok"


def test_rename_keeps_verify_ok(tmp_path, capsys):
    _, target = install(tmp_path)
    capsys.readouterr()
    assert main(["rename", "demo", "better-demo",
                 "--target", str(target)]) == 0
    capsys.readouterr()
    report = verify_library(target)
    assert [(e.name, e.status) for e in report.entries] == [
        ("better-demo", "ok")]


def test_malformed_files_record_is_lockfile_error(tmp_path):
    record_install(tmp_path, "demo", "/x/demo")
    data = json.loads((tmp_path / ".skillpack-lock.json").read_text())
    data["skills"][0]["files"] = {"SKILL.md": 42}
    (tmp_path / ".skillpack-lock.json").write_text(json.dumps(data))
    with pytest.raises(SkillpackError, match="malformed files"):
        read_lock(tmp_path)
