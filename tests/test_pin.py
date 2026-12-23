"""Tests for pin/unpin: hold a known-good version against updates.

A pin lives in the lockfile entry. `update` skips pinned skills
(status ``pinned``, dry runs included) unless ``--force``; `outdated`
still reports them (``pinned: true``, ``[pinned]`` marker) but a
pinned outdated skill alone does not fail the check — it is a
deliberate hold, not an action item.
"""

import json
import shutil

import pytest

from skillpack import (SkillpackError, check_outdated, list_pins,
                       pin_skill, pinned_names, show_skill, unpin_skill,
                       update_skills)
from skillpack.cli import main
from skillpack.lockfile import LOCK_FILENAME, read_lock, record_install


@pytest.fixture(autouse=True)
def no_default_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLPACK_REGISTRY",
                       str(tmp_path / "no-such-registry.json"))


def write_versioned(folder, version="1.0.0", body="# Demo\n\nDo the thing.\n"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\n"
        "description: A useful demo skill for testing purposes.\n"
        f"version: {version}\n---\n\n{body}",
        encoding="utf-8")
    return folder


def install(tmp_path, name="alpha", version="1.0.0", target=None):
    source = write_versioned(tmp_path / "src" / name, version)
    target = target or (tmp_path / "installed")
    assert main(["install", str(source), "--target", str(target)]) == 0
    return source, target


def test_pin_unpin_roundtrip(tmp_path, capsys):
    _source, target = install(tmp_path)
    capsys.readouterr()
    assert main(["pin", "alpha", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "pinned: alpha v1.0.0" in out
    assert "summary: 1 pinned, 0 unchanged, 0 failed" in out
    assert read_lock(target)["alpha"].pinned is True
    raw = json.loads((target / LOCK_FILENAME).read_text())
    assert raw["skills"][0]["pinned"] is True
    assert pinned_names(target) == ["alpha"]
    assert [pin.name for pin in list_pins(target)] == ["alpha"]

    assert main(["unpin", "alpha", "--target", str(target)]) == 0
    assert "unpinned: alpha" in capsys.readouterr().out
    assert read_lock(target)["alpha"].pinned is False
    # Unpinned serializes exactly like a pre-pin entry: no key at all.
    raw = json.loads((target / LOCK_FILENAME).read_text())
    assert "pinned" not in raw["skills"][0]
    assert pinned_names(target) == []


def test_pin_unpin_idempotent(tmp_path):
    _source, target = install(tmp_path)
    first = pin_skill("alpha", target)
    assert (first.status, first.changed, first.pinned) == \
        ("pinned", True, True)
    again = pin_skill("alpha", target)
    assert (again.status, again.changed, again.ok) == \
        ("already-pinned", False, True)
    removed = unpin_skill("alpha", target)
    assert (removed.status, removed.changed) == ("unpinned", True)
    noop = unpin_skill("alpha", target)
    assert (noop.status, noop.changed, noop.ok) == \
        ("not-pinned", False, True)
    assert noop.to_dict()["pinned"] is False


def test_legacy_lockfile_without_pinned_reads_unpinned(tmp_path):
    target = tmp_path / "installed"
    write_versioned(target / "alpha")
    (target / LOCK_FILENAME).write_text(json.dumps({
        "format": 1,
        "skills": [{"name": "alpha", "source": "/somewhere/alpha",
                    "version": "1.0.0",
                    "installed_at": "2026-01-01T00:00:00+00:00"}],
    }), encoding="utf-8")
    assert read_lock(target)["alpha"].pinned is False
    assert pinned_names(target) == []
    # And it can be pinned from that legacy state.
    assert pin_skill("alpha", target).changed is True
    assert read_lock(target)["alpha"].pinned is True


def test_malformed_pinned_flag_is_an_error(tmp_path):
    target = tmp_path / "installed"
    write_versioned(target / "alpha")
    (target / LOCK_FILENAME).write_text(json.dumps({
        "format": 1,
        "skills": [{"name": "alpha", "source": "/somewhere/alpha",
                    "pinned": "yes"}],
    }), encoding="utf-8")
    with pytest.raises(SkillpackError, match="malformed pinned"):
        read_lock(target)


def test_pin_unrecorded_skill_explains(tmp_path, capsys):
    target = tmp_path / "installed"
    write_versioned(target / "orphan")  # folder, but no lockfile entry
    with pytest.raises(SkillpackError, match="no lockfile entry"):
        pin_skill("orphan", target)
    assert main(["pin", "orphan", "--target", str(target)]) == 1
    assert "reinstall it once" in capsys.readouterr().err
    assert not (target / LOCK_FILENAME).exists()


def test_pin_missing_skill_errors(tmp_path):
    _source, target = install(tmp_path)
    with pytest.raises(SkillpackError, match="not installed"):
        pin_skill("nope", target)
    with pytest.raises(SkillpackError, match="not installed"):
        unpin_skill("nope", target)
    with pytest.raises(SkillpackError, match="not a skill name"):
        pin_skill("../alpha", target)


def test_pin_recorded_but_folder_gone_and_unpin_still_works(tmp_path):
    _source, target = install(tmp_path)
    pin_skill("alpha", target)
    shutil.rmtree(target / "alpha")
    # Already pinned: idempotent no-op even with the folder gone...
    assert pin_skill("alpha", target).status == "already-pinned"
    # ...unpin works from the entry alone, so update can restore it.
    assert unpin_skill("alpha", target).status == "unpinned"
    with pytest.raises(SkillpackError, match="folder is gone"):
        pin_skill("alpha", target)


def test_batch_pin_partial_failure(tmp_path, capsys):
    _source, target = install(tmp_path)
    install(tmp_path, "beta", target=target)
    capsys.readouterr()
    code = main(["pin", "alpha", "nope", "beta",
                 "--target", str(target), "--json"])
    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["action"] == "pin"
    assert payload["summary"] == {"total": 3, "changed": 2,
                                   "unchanged": 0, "failed": 1}
    by_name = {r["name"]: r for r in payload["results"]}
    assert by_name["alpha"]["status"] == "pinned"
    assert by_name["beta"]["pinned"] is True
    assert by_name["nope"]["status"] == "failed"
    assert by_name["nope"]["ok"] is False
    assert "not installed" in by_name["nope"]["error"]
    assert pinned_names(target) == ["alpha", "beta"]


def test_pin_list_cli_and_json(tmp_path, capsys):
    _source, target = install(tmp_path)
    capsys.readouterr()
    # Bare `pin` lists; nothing pinned yet is success, not an error.
    assert main(["pin", "--target", str(target)]) == 0
    assert "no pinned skills" in capsys.readouterr().out
    pin_skill("alpha", target)
    assert main(["pin", "--list", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "pinned: alpha v1.0.0" in out
    assert "summary: 1 pinned skill(s)" in out
    assert main(["pin", "--list", "--target", str(target),
                 "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 1
    assert payload["pinned"][0]["name"] == "alpha"
    assert payload["pinned"][0]["pinned"] is True
    # --list with names is a usage error, pinning nothing.
    assert main(["pin", "--list", "alpha",
                 "--target", str(target)]) == 2
    capsys.readouterr()


def test_update_skips_pinned(tmp_path, capsys):
    source, target = install(tmp_path)
    install(tmp_path, "beta", target=target)
    pin_skill("alpha", target)
    write_versioned(source, "2.0.0", body="# Alpha\n\nNewer.\n")
    write_versioned(tmp_path / "src" / "beta", "2.0.0")
    capsys.readouterr()
    assert main(["update", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "pinned: alpha v1.0.0" in out
    assert "update skipped" in out
    assert "updated: beta" in out
    assert "1 pinned" in out and "0 failed" in out
    assert "Newer" not in (target / "alpha" / "SKILL.md").read_text()
    assert read_lock(target)["alpha"].version == "1.0.0"
    assert read_lock(target)["beta"].version == "2.0.0"


def test_update_dry_run_reports_pinned_and_writes_nothing(tmp_path):
    source, target = install(tmp_path)
    pin_skill("alpha", target)
    write_versioned(source, "2.0.0")
    before = (target / LOCK_FILENAME).read_bytes()
    report = update_skills(["alpha"], target, dry_run=True)
    [result] = report.results
    assert result.status == "pinned"
    assert result.pinned is True
    assert result.available_version == "2.0.0"
    assert report.summary["pinned"] == 1
    assert result.to_dict()["pinned"] is True
    assert (target / LOCK_FILENAME).read_bytes() == before


def test_update_force_overrides_pin_and_keeps_it(tmp_path, capsys):
    source, target = install(tmp_path)
    pin_skill("alpha", target)
    write_versioned(source, "2.0.0", body="# Alpha\n\nNewer.\n")
    capsys.readouterr()
    assert main(["update", "alpha", "--target", str(target),
                 "--force", "--json"]) == 0
    [result] = json.loads(capsys.readouterr().out)["results"]
    assert result["status"] == "updated"
    assert result["version"] == "2.0.0"
    assert result["pinned"] is True
    assert "pin kept" in result["detail"]
    assert "Newer" in (target / "alpha" / "SKILL.md").read_text()
    # The pin survived the forced update: plain update skips again.
    assert read_lock(target)["alpha"].pinned is True
    write_versioned(source, "3.0.0")
    assert update_skills(["alpha"], target).results[0].status == "pinned"
    assert read_lock(target)["alpha"].version == "2.0.0"


def test_reinstall_and_record_preserve_pin(tmp_path, capsys):
    source, target = install(tmp_path)
    pin_skill("alpha", target)
    # A plain re-record (what reinstall/update do) keeps the pin...
    record_install(target, "alpha", str(source), version="1.0.0")
    assert read_lock(target)["alpha"].pinned is True
    # ...unless explicitly overridden.
    record_install(target, "alpha", str(source), version="1.0.0",
                   pinned=False)
    assert read_lock(target)["alpha"].pinned is False
    # Reinstalling over a pinned skill via the CLI keeps it too.
    pin_skill("alpha", target)
    capsys.readouterr()
    assert main(["install", str(source), "--target", str(target),
                 "--force"]) == 0
    capsys.readouterr()
    assert read_lock(target)["alpha"].pinned is True


def test_rename_preserves_pin(tmp_path, capsys):
    _source, target = install(tmp_path)
    pin_skill("alpha", target)
    capsys.readouterr()
    assert main(["rename", "alpha", "beta",
                 "--target", str(target)]) == 0
    capsys.readouterr()
    assert read_lock(target)["beta"].pinned is True
    assert pinned_names(target) == ["beta"]


def test_outdated_flags_pinned_and_does_not_fail(tmp_path, capsys):
    source, target = install(tmp_path)
    pin_skill("alpha", target)
    write_versioned(source, "2.0.0")
    report = check_outdated(
        target, env={"SKILLPACK_REGISTRY": str(tmp_path / "absent.json")})
    [entry] = report.entries
    assert entry.status == "outdated"  # still reported, never hidden
    assert entry.pinned is True
    assert "pinned" in entry.detail
    assert report.any_outdated is False  # deliberate hold, not a gate
    assert report.any_pinned_outdated is True
    assert entry.to_dict()["pinned"] is True
    assert report.to_dict()["any_pinned_outdated"] is True
    capsys.readouterr()
    assert main(["outdated", str(target)]) == 0
    out = capsys.readouterr().out
    assert "OUTDATED  alpha [pinned] 1.0.0 -> 2.0.0" in out
    assert "run: skillpack update alpha" not in out
    # Unpin and the same state fails the check again.
    unpin_skill("alpha", target)
    assert main(["outdated", str(target)]) == 1
    assert "[pinned]" not in capsys.readouterr().out


def test_outdated_unpinned_still_fails_beside_pinned(tmp_path):
    source, target = install(tmp_path)
    beta_src, _ = install(tmp_path, "beta", target=target)
    pin_skill("alpha", target)
    write_versioned(source, "2.0.0")
    write_versioned(beta_src, "2.0.0")
    report = check_outdated(
        target, env={"SKILLPACK_REGISTRY": str(tmp_path / "absent.json")})
    assert report.any_outdated is True  # beta is actionable
    assert report.any_pinned_outdated is True


def test_show_mentions_pinned(tmp_path, capsys):
    _source, target = install(tmp_path)
    assert show_skill("alpha", target).pinned is False
    pin_skill("alpha", target)
    detail = show_skill("alpha", target)
    assert detail.pinned is True
    assert detail.to_dict()["pinned"] is True
    capsys.readouterr()
    assert main(["show", "alpha", "--target", str(target)]) == 0
    assert "pinned: yes" in capsys.readouterr().out


# --- pinned version / time, drift, and list surfacing (0.34.0) ---

def test_pin_records_pinned_version_and_time(tmp_path, capsys):
    _source, target = install(tmp_path)
    result = pin_skill("alpha", target)
    assert result.pinned_version == "1.0.0"
    assert result.pinned_at  # ISO timestamp recorded
    assert result.drifted is False
    assert result.to_dict()["pinned_version"] == "1.0.0"
    entry = read_lock(target)["alpha"]
    assert entry.pinned_version == "1.0.0"
    assert entry.pinned_at == result.pinned_at
    assert entry.effective_pinned_version == "1.0.0"
    assert entry.pin_drifted is False
    raw = json.loads((target / LOCK_FILENAME).read_text())
    assert raw["skills"][0]["pinned_version"] == "1.0.0"
    assert raw["skills"][0]["pinned_at"] == result.pinned_at
    # Unpin clears the metadata, not just the flag.
    removed = unpin_skill("alpha", target)
    assert removed.pinned_version is None
    assert "was pinned at v1.0.0" in removed.detail
    raw = json.loads((target / LOCK_FILENAME).read_text())
    assert "pinned" not in raw["skills"][0]
    assert "pinned_version" not in raw["skills"][0]
    assert "pinned_at" not in raw["skills"][0]


def test_legacy_flag_only_pin_holds_recorded_version(tmp_path):
    target = tmp_path / "installed"
    write_versioned(target / "alpha")
    (target / LOCK_FILENAME).write_text(json.dumps({
        "format": 1,
        "skills": [{"name": "alpha", "source": "/somewhere/alpha",
                    "version": "1.0.0", "pinned": True,
                    "installed_at": "2026-01-01T00:00:00+00:00"}],
    }), encoding="utf-8")
    entry = read_lock(target)["alpha"]
    assert entry.pinned is True
    assert entry.pinned_version is None  # nothing recorded then
    assert entry.effective_pinned_version == "1.0.0"
    assert entry.pin_drifted is False
    [pin] = list_pins(target)
    assert pin.pinned_version == "1.0.0"
    # Pinning again is a no-op (no drift), not a rewrite.
    again = pin_skill("alpha", target)
    assert (again.status, again.changed) == ("already-pinned", False)
    assert again.pinned_version == "1.0.0"


def test_malformed_pinned_version_and_at_are_errors(tmp_path):
    target = tmp_path / "installed"
    write_versioned(target / "alpha")
    for field in ("pinned_version", "pinned_at"):
        (target / LOCK_FILENAME).write_text(json.dumps({
            "format": 1,
            "skills": [{"name": "alpha", "source": "/somewhere/alpha",
                        "pinned": True, field: 123}],
        }), encoding="utf-8")
        with pytest.raises(SkillpackError, match=f"malformed {field}"):
            read_lock(target)


def test_pin_metadata_without_flag_is_dropped(tmp_path):
    target = tmp_path / "installed"
    write_versioned(target / "alpha")
    (target / LOCK_FILENAME).write_text(json.dumps({
        "format": 1,
        "skills": [{"name": "alpha", "source": "/somewhere/alpha",
                    "version": "1.0.0",
                    "pinned_version": "0.9.0",
                    "pinned_at": "2026-01-01T00:00:00+00:00"}],
    }), encoding="utf-8")
    entry = read_lock(target)["alpha"]
    assert entry.pinned is False
    assert entry.pinned_version is None
    assert entry.effective_pinned_version is None


def test_force_update_drifts_and_repin_moves_pin(tmp_path, capsys):
    source, target = install(tmp_path)
    pin_skill("alpha", target)
    write_versioned(source, "2.0.0")
    capsys.readouterr()
    assert main(["update", "alpha", "--target", str(target),
                 "--force", "--json"]) == 0
    [result] = json.loads(capsys.readouterr().out)["results"]
    assert result["pinned"] is True
    assert result["pinned_version"] == "1.0.0"  # pin did not move
    assert "pin at v1.0.0" in result["detail"]
    assert "re-pins at v2.0.0" in result["detail"]
    entry = read_lock(target)["alpha"]
    assert (entry.version, entry.pinned_version) == ("2.0.0", "1.0.0")
    assert entry.pin_drifted is True
    # Plain update still skips, and now reports the drift.
    skipped = update_skills(["alpha"], target).results[0]
    assert skipped.status == "pinned"
    assert skipped.pinned_version == "1.0.0"
    assert "pinned at v1.0.0" in skipped.detail
    assert "drifted" in skipped.detail
    # Pinning again re-pins at the installed version (a change).
    repinned = pin_skill("alpha", target)
    assert (repinned.status, repinned.changed) == ("pinned", True)
    assert repinned.pinned_version == "2.0.0"
    assert "re-pinned at v2.0.0 (was pinned at v1.0.0)" in repinned.detail
    assert read_lock(target)["alpha"].pin_drifted is False
    # And once more is the usual idempotent no-op.
    assert pin_skill("alpha", target).status == "already-pinned"


def test_repin_drifted_but_folder_gone_errors(tmp_path):
    source, target = install(tmp_path)
    pin_skill("alpha", target)
    record_install(target, "alpha", str(source), version="2.0.0")
    assert read_lock(target)["alpha"].pin_drifted is True
    shutil.rmtree(target / "alpha")
    with pytest.raises(SkillpackError, match="folder is gone"):
        pin_skill("alpha", target)
    # Unpin still works from the entry alone.
    assert unpin_skill("alpha", target).status == "unpinned"


def test_record_install_preserves_pinned_version(tmp_path):
    source, target = install(tmp_path)
    pinned = pin_skill("alpha", target)
    record_install(target, "alpha", str(source), version="9.9.9")
    entry = read_lock(target)["alpha"]
    assert entry.pinned is True
    assert entry.pinned_version == "1.0.0"
    assert entry.pinned_at == pinned.pinned_at
    assert entry.pin_drifted is True
    # Explicit pinned=True pins at the recorded version...
    record_install(target, "alpha", str(source), version="9.9.9",
                   pinned=True)
    entry = read_lock(target)["alpha"]
    assert entry.pinned_version == "9.9.9"
    assert entry.pin_drifted is False
    # ...and pinned=False clears flag and metadata.
    record_install(target, "alpha", str(source), version="9.9.9",
                   pinned=False)
    entry = read_lock(target)["alpha"]
    assert entry.pinned is False
    assert entry.pinned_version is None and entry.pinned_at is None


def test_list_surfaces_pinned_text_and_json(tmp_path, capsys):
    _source, target = install(tmp_path)
    install(tmp_path, "beta", target=target)
    pin_skill("alpha", target)
    capsys.readouterr()
    assert main(["list", str(target)]) == 0
    out = capsys.readouterr().out
    assert "[pinned v1.0.0]" in out
    beta_line = [line for line in out.splitlines()
                 if line.startswith("beta")][0]
    assert "[pinned" not in beta_line
    assert main(["list", str(target), "--json"]) == 0
    rows = {row["name"]: row
            for row in json.loads(capsys.readouterr().out)}
    assert rows["alpha"]["pinned"] is True
    assert rows["alpha"]["pinned_version"] == "1.0.0"
    assert rows["beta"]["pinned"] is False
    assert rows["beta"]["pinned_version"] is None
    # Drift is shown in the marker, not hidden.
    record_install(target, "alpha", rows["alpha"]["source"],
                   version="2.0.0")
    assert main(["list", str(target)]) == 0
    assert "[pinned v1.0.0, installed v2.0.0]" in capsys.readouterr().out


def test_show_reports_pinned_version_and_drift(tmp_path, capsys):
    source, target = install(tmp_path)
    pin_skill("alpha", target)
    detail = show_skill("alpha", target)
    assert detail.pinned_version == "1.0.0"
    assert detail.pinned_at
    assert detail.pin_drifted is False
    payload = detail.to_dict()
    assert payload["pinned_version"] == "1.0.0"
    assert payload["pin_drifted"] is False
    record_install(target, "alpha", str(source), version="2.0.0")
    detail = show_skill("alpha", target)
    assert detail.pin_drifted is True
    capsys.readouterr()
    assert main(["show", "alpha", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "pinned: yes at v1.0.0" in out
    assert "pin drift: installed v2.0.0" in out


def test_outdated_reports_pinned_version(tmp_path):
    source, target = install(tmp_path)
    pin_skill("alpha", target)
    write_versioned(source, "2.0.0")
    report = check_outdated(
        target, env={"SKILLPACK_REGISTRY": str(tmp_path / "absent.json")})
    [entry] = report.entries
    assert entry.pinned_version == "1.0.0"
    assert entry.to_dict()["pinned_version"] == "1.0.0"
    assert "pinned at v1.0.0" in entry.detail


def test_pin_list_shows_drift(tmp_path, capsys):
    source, target = install(tmp_path)
    pin_skill("alpha", target)
    record_install(target, "alpha", str(source), version="2.0.0")
    [pin] = list_pins(target)
    assert pin.drifted is True
    assert pin.to_dict()["drifted"] is True
    assert "drifted from the pin at v1.0.0" in pin.detail
    capsys.readouterr()
    assert main(["pin", "--list", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "pinned: alpha v1.0.0" in out
    assert "drifted" in out


def test_rename_preserves_pinned_version(tmp_path, capsys):
    _source, target = install(tmp_path)
    pinned = pin_skill("alpha", target)
    capsys.readouterr()
    assert main(["rename", "alpha", "beta",
                 "--target", str(target)]) == 0
    capsys.readouterr()
    entry = read_lock(target)["beta"]
    assert entry.pinned_version == "1.0.0"
    assert entry.pinned_at == pinned.pinned_at


def test_bundle_roundtrip_preserves_pinned_version(tmp_path):
    from skillpack import export_bundle, import_bundle

    _source, target = install(tmp_path)
    pinned = pin_skill("alpha", target)
    archive = tmp_path / "bundle.zip"
    export_bundle(archive, target)
    restored = tmp_path / "restored"
    import_bundle(archive, restored)
    entry = read_lock(restored)["alpha"]
    assert entry.pinned is True
    assert entry.pinned_version == "1.0.0"
    assert entry.pinned_at == pinned.pinned_at
