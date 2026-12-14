import json

import pytest
from conftest import write_skill

from skillpack.cli import main
from skillpack.core import SkillpackError
from skillpack.lockfile import LOCK_FILENAME, read_lock, record_install


def test_read_lock_missing_is_empty(tmp_path):
    assert read_lock(tmp_path) == {}


def test_record_and_read_round_trip(tmp_path):
    record_install(tmp_path, "demo", "github:alice/pack/skills/demo", version="1.2.0")
    record_install(tmp_path, "alpha", "/somewhere/alpha")
    lock = read_lock(tmp_path)
    assert lock["demo"].source == "github:alice/pack/skills/demo"
    assert lock["demo"].version == "1.2.0"
    assert lock["demo"].installed_at
    assert lock["alpha"].version is None
    # Sorted by name on disk, plain JSON.
    data = json.loads((tmp_path / LOCK_FILENAME).read_text())
    assert [s["name"] for s in data["skills"]] == ["alpha", "demo"]


def test_record_refreshes_existing_entry(tmp_path):
    record_install(tmp_path, "demo", "/old/demo", version="1.0.0")
    record_install(tmp_path, "demo", "/new/demo", version="2.0.0")
    lock = read_lock(tmp_path)
    assert len(lock) == 1
    assert lock["demo"].source == "/new/demo"
    assert lock["demo"].version == "2.0.0"


def test_corrupt_lockfile_is_an_error_not_silently_wiped(tmp_path):
    (tmp_path / LOCK_FILENAME).write_text("{not json", encoding="utf-8")
    with pytest.raises(SkillpackError, match="lockfile"):
        read_lock(tmp_path)
    with pytest.raises(SkillpackError, match="lockfile"):
        record_install(tmp_path, "demo", "/x/demo")


def test_install_records_lockfile_and_update_reinstalls(tmp_path, capsys):
    source = tmp_path / "src" / "demo"
    write_skill(source, body="# Demo\n\nVersion one.\n")
    target = tmp_path / "installed"
    assert main(["install", str(source), "--target", str(target)]) == 0
    lock = read_lock(target)
    assert lock["demo"].source == str(source.resolve())

    # Change the source, then update pulls the new content in.
    write_skill(source, body="# Demo\n\nVersion two, improved.\n")
    assert main(["update", "demo", "--target", str(target)]) == 0
    assert "updated: demo" in capsys.readouterr().out
    assert "Version two" in (target / "demo" / "SKILL.md").read_text()


def test_update_all_and_unknown_name(tmp_path, capsys):
    target = tmp_path / "installed"
    for name in ("alpha", "beta"):
        src = write_skill(tmp_path / "src" / name)
        assert main(["install", str(src), "--target", str(target)]) == 0
    capsys.readouterr()
    assert main(["update", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "updated: alpha" in out and "updated: beta" in out
    assert main(["update", "nope", "--target", str(target)]) == 1
    assert "not in the lockfile" in capsys.readouterr().err


def test_update_without_lockfile_fails_cleanly(tmp_path, capsys):
    assert main(["update", "--target", str(tmp_path)]) == 1
    assert "no installs recorded" in capsys.readouterr().err


def test_list_json_includes_recorded_source(tmp_path, capsys):
    src = write_skill(tmp_path / "src" / "demo")
    target = tmp_path / "installed"
    assert main(["install", str(src), "--target", str(target)]) == 0
    capsys.readouterr()
    assert main(["list", str(target), "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 1
    assert rows[0]["name"] == "demo"
    assert rows[0]["ok"] is True
    assert rows[0]["source"] == str(src.resolve())


def test_doctor_ignores_lockfile(tmp_path, capsys):
    src = write_skill(tmp_path / "src" / "demo")
    target = tmp_path / "installed"
    assert main(["install", str(src), "--target", str(target)]) == 0
    capsys.readouterr()
    assert main(["doctor", str(target)]) == 0
    assert "stray" not in capsys.readouterr().out
