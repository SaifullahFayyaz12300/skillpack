import json

import pytest
from conftest import write_skill

from skillpack import SkillpackError, check_outdated, pack_skill, record_install
from skillpack.cli import main
from skillpack.outdated import compare_versions, parse_version


def write_versioned(folder, version=None):
    """A valid skill folder, optionally declaring *version*."""
    write_skill(folder)
    if version is not None:
        skill_md = folder / "SKILL.md"
        skill_md.write_text(
            skill_md.read_text(encoding="utf-8").replace(
                "---\n\n", f"version: {version}\n---\n\n", 1),
            encoding="utf-8")
    return folder


def check(tmp_path, directory, **kwargs):
    """check_outdated isolated from the developer's real registry."""
    kwargs.setdefault(
        "env", {"SKILLPACK_REGISTRY": str(tmp_path / "absent-registry.json")})
    return check_outdated(directory, **kwargs)


def installed(tmp_path, name="demo", version="1.0.0", source=None,
              lock_version=None):
    """A skills dir holding *name* at *version*, recorded from *source*."""
    skills = tmp_path / "skills"
    write_versioned(skills / name, version)
    if source is not None:
        record_install(skills, name, str(source),
                       version=lock_version if lock_version is not None
                       else version)
    return skills


def source_skill(tmp_path, name="demo", version="2.0.0"):
    return write_versioned(tmp_path / "sources" / name, version)


def write_index(tmp_path, entries):
    index = tmp_path / "registry.json"
    index.write_text(json.dumps([
        {"name": name, "description": f"The {name} skill.", **extra}
        for name, extra in entries
    ]), encoding="utf-8")
    return index


def only_entry(report):
    assert len(report.entries) == 1
    return report.entries[0]


# --- version comparison -------------------------------------------------

@pytest.mark.parametrize("left,right,expected", [
    ("1.0.0", "2.0.0", -1),
    ("2.0.0", "1.0.0", 1),
    ("1.2.0", "1.2.0", 0),
    ("v1.2.0", "1.2.0", 0),
    ("1.2", "1.2.0", 0),
    ("1.2.0.0", "1.2", 0),
    ("1.10.0", "1.9.0", 1),
    ("1.9.0", "1.10.0", -1),
    ("1.2.0-rc1", "1.2.0", 0),
    ("1.2.0+build5", "1.2.1", -1),
    ("2", "1.9.9", 1),
])
def test_compare_versions(left, right, expected):
    assert compare_versions(left, right) == expected


@pytest.mark.parametrize("bad", ["latest", "1.x", "", " ", "v", "1..2",
                                 None, "1.2.x"])
def test_unparseable_versions(bad):
    assert parse_version(bad) is None
    assert compare_versions(bad, "1.0.0") is None
    assert compare_versions("1.0.0", bad) is None


# --- recorded local source ----------------------------------------------

@pytest.mark.parametrize("source_version,status", [
    ("2.0.0", "outdated"),
    ("1.0.0", "up-to-date"),
    ("0.9.0", "ahead"),
])
def test_local_source_versions(tmp_path, source_version, status):
    source = source_skill(tmp_path, version=source_version)
    skills = installed(tmp_path, source=source)
    report = check(tmp_path, skills)
    entry = only_entry(report)
    assert entry.status == status
    assert entry.installed_version == "1.0.0"
    assert entry.available_version == source_version
    assert entry.checked_via == "source"
    assert entry.source == str(source)
    assert report.any_outdated is (status == "outdated")


def test_archive_source(tmp_path):
    source = source_skill(tmp_path, version="2.0.0")
    archive = pack_skill(source, output=tmp_path / "demo.skillpack.zip")
    skills = installed(tmp_path, source=archive)
    entry = only_entry(check(tmp_path, skills))
    assert entry.status == "outdated"
    assert entry.available_version == "2.0.0"
    assert entry.checked_via == "source"


def test_source_gone_is_unknown(tmp_path):
    skills = installed(tmp_path, source=tmp_path / "gone" / "demo")
    entry = only_entry(check(tmp_path, skills))
    assert entry.status == "unknown"
    assert entry.available_version is None
    assert "no longer exists" in entry.detail


def test_source_without_version_is_unknown(tmp_path):
    source = write_versioned(tmp_path / "sources" / "demo", None)
    skills = installed(tmp_path, source=source)
    entry = only_entry(check(tmp_path, skills))
    assert entry.status == "unknown"
    assert "declares no version" in entry.detail


def test_unreadable_archive_source_is_unknown(tmp_path):
    archive = tmp_path / "demo.skillpack.zip"
    archive.write_bytes(b"not a zip")
    skills = installed(tmp_path, source=archive)
    entry = only_entry(check(tmp_path, skills))
    assert entry.status == "unknown"
    assert "unreadable" in entry.detail


# --- registry ------------------------------------------------------------

def test_registry_newer_for_github_source(tmp_path):
    skills = installed(tmp_path, source="github:alice/pack/skills/demo")
    index = write_index(tmp_path, [("demo", {"version": "1.2.0"})])
    entry = only_entry(check(tmp_path, skills, index=index))
    assert entry.status == "outdated"
    assert entry.available_version == "1.2.0"
    assert entry.checked_via == "registry"
    assert "GitHub" not in entry.detail


def test_github_without_registry_is_unknown(tmp_path):
    skills = installed(tmp_path, source="github:alice/pack/skills/demo")
    entry = only_entry(check(tmp_path, skills))
    assert entry.status == "unknown"
    assert entry.available_version is None
    assert entry.checked_via is None
    assert "GitHub" in entry.detail
    assert "registry" in entry.detail


def test_highest_candidate_wins(tmp_path):
    source = source_skill(tmp_path, version="1.5.0")
    skills = installed(tmp_path, source=source)
    index = write_index(tmp_path, [("demo", {"version": "2.0.0"})])
    entry = only_entry(check(tmp_path, skills, index=index))
    assert (entry.available_version, entry.checked_via) == ("2.0.0", "registry")


def test_source_higher_than_registry_wins(tmp_path):
    source = source_skill(tmp_path, version="3.0.0")
    skills = installed(tmp_path, source=source)
    index = write_index(tmp_path, [("demo", {"version": "2.0.0"})])
    entry = only_entry(check(tmp_path, skills, index=index))
    assert (entry.available_version, entry.checked_via) == ("3.0.0", "source")


def test_both_candidates_agreeing(tmp_path):
    source = source_skill(tmp_path, version="2.0.0")
    skills = installed(tmp_path, source=source)
    index = write_index(tmp_path, [("demo", {"version": "v2.0"})])
    entry = only_entry(check(tmp_path, skills, index=index))
    assert entry.status == "outdated"
    assert entry.checked_via == "source+registry"


def test_default_registry_used_when_it_exists(tmp_path):
    skills = installed(tmp_path, source="github:alice/pack/skills/demo")
    index = write_index(tmp_path, [("demo", {"version": "1.2.0"})])
    entry = only_entry(check_outdated(
        skills, env={"SKILLPACK_REGISTRY": str(index)}))
    assert entry.status == "outdated"
    assert entry.checked_via == "registry"


def test_explicit_missing_index_errors(tmp_path):
    skills = installed(tmp_path, source=source_skill(tmp_path))
    with pytest.raises(SkillpackError, match="registry index not found"):
        check(tmp_path, skills, index=tmp_path / "nope.json")


def test_explicit_malformed_index_errors(tmp_path):
    skills = installed(tmp_path, source=source_skill(tmp_path))
    index = tmp_path / "registry.json"
    index.write_text("{not json", encoding="utf-8")
    with pytest.raises(SkillpackError, match="cannot read registry index"):
        check(tmp_path, skills, index=index)


# --- missing / unrecorded / unknown --------------------------------------

def test_missing_folder(tmp_path):
    source = source_skill(tmp_path, version="2.0.0")
    skills = tmp_path / "skills"
    skills.mkdir()
    record_install(skills, "demo", str(source), version="1.0.0")
    entry = only_entry(check(tmp_path, skills))
    assert entry.status == "missing"
    assert entry.installed_version == "1.0.0"  # from the lockfile
    assert entry.available_version == "2.0.0"
    assert "folder is gone" in entry.detail
    assert "skillpack remove demo" in entry.detail


def test_unrecorded_folder_without_registry(tmp_path):
    skills = installed(tmp_path)  # no source recorded
    entry = only_entry(check(tmp_path, skills))
    assert entry.status == "unrecorded"
    assert entry.source is None
    assert "no lockfile entry" in entry.detail


def test_unrecorded_folder_registry_newer_is_outdated(tmp_path):
    skills = installed(tmp_path)
    index = write_index(tmp_path, [("demo", {"version": "2.0.0"})])
    entry = only_entry(check(tmp_path, skills, index=index))
    assert entry.status == "outdated"
    assert entry.checked_via == "registry"
    assert "not in the lockfile" in entry.detail


def test_unrecorded_folder_registry_equal_is_up_to_date(tmp_path):
    skills = installed(tmp_path)
    index = write_index(tmp_path, [("demo", {"version": "1.0"})])
    entry = only_entry(check(tmp_path, skills, index=index))
    assert entry.status == "up-to-date"
    assert "not in the lockfile" in entry.detail


def test_no_installed_version_is_unknown(tmp_path):
    source = source_skill(tmp_path, version="2.0.0")
    skills = installed(tmp_path, version=None, source=source,
                       lock_version="0.5.0")
    entry = only_entry(check(tmp_path, skills))
    assert entry.status == "unknown"
    # Folder exists, so its (missing) version wins over the lockfile's.
    assert entry.installed_version is None
    assert entry.available_version == "2.0.0"
    assert "declares no version" in entry.detail


def test_unparseable_installed_version_is_unknown(tmp_path):
    source = source_skill(tmp_path, version="2.0.0")
    skills = installed(tmp_path, version="banana", source=source)
    entry = only_entry(check(tmp_path, skills))
    assert entry.status == "unknown"
    assert entry.installed_version == "banana"
    assert "cannot be compared" in entry.detail


def test_unparseable_available_version_is_unknown(tmp_path):
    source = source_skill(tmp_path, version="latest")
    skills = installed(tmp_path, source=source)
    entry = only_entry(check(tmp_path, skills))
    assert entry.status == "unknown"
    assert entry.available_version == "latest"
    assert entry.checked_via == "source"
    assert "cannot be compared" in entry.detail


def test_empty_directory(tmp_path):
    skills = tmp_path / "skills"
    skills.mkdir()
    report = check(tmp_path, skills)
    assert report.entries == []
    assert report.any_outdated is False
    assert report.summary["total"] == 0


def test_report_summary_and_dict(tmp_path):
    source = source_skill(tmp_path, version="2.0.0")
    skills = installed(tmp_path, source=source)
    write_versioned(skills / "other", "1.0.0")  # unrecorded
    report = check(tmp_path, skills)
    assert [e.name for e in report.entries] == ["demo", "other"]
    assert report.any_outdated is True
    assert report.summary == {
        "total": 2, "outdated": 1, "up-to-date": 0, "ahead": 0,
        "unknown": 0, "missing": 0, "unrecorded": 1,
    }
    payload = report.to_dict()
    assert payload["directory"] == str(skills)
    assert payload["any_outdated"] is True
    assert payload["entries"][0] == {
        "name": "demo", "installed_version": "1.0.0",
        "available_version": "2.0.0", "status": "outdated",
        "source": str(source), "checked_via": "source", "detail": "",
        "pinned": False, "pinned_version": None,
    }


# --- CLI ------------------------------------------------------------------

@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLPACK_REGISTRY",
                       str(tmp_path / "absent-registry.json"))


def test_cli_outdated_exit_code_and_output(tmp_path, capsys, cli_env):
    source = source_skill(tmp_path, version="1.2.0")
    skills = installed(tmp_path, source=source)
    assert main(["outdated", str(skills)]) == 1
    out = capsys.readouterr().out
    assert "OUTDATED  demo 1.0.0 -> 1.2.0" in out
    assert "(from source; run: skillpack update demo)" in out
    assert "summary: 1 skill(s) checked, 1 outdated" in out


def test_cli_up_to_date_exit_zero(tmp_path, capsys, cli_env):
    source = source_skill(tmp_path, version="1.0.0")
    skills = installed(tmp_path, source=source)
    assert main(["outdated", str(skills)]) == 0
    out = capsys.readouterr().out
    assert "OK" in out and "demo v1.0.0" in out


def test_cli_unknown_and_missing_do_not_fail(tmp_path, capsys, cli_env):
    skills = installed(tmp_path, source="github:alice/pack/skills/demo")
    record_install(skills, "gone", str(tmp_path / "gone"), version="1.0.0")
    assert main(["outdated", str(skills)]) == 0
    out = capsys.readouterr().out
    assert "UNKNOWN" in out and "GitHub" in out
    assert "MISSING" in out and "gone" in out


def test_cli_json_shape_and_exit_code(tmp_path, capsys, cli_env):
    skills = installed(tmp_path, source="github:alice/pack/skills/demo")
    index = write_index(tmp_path, [("demo", {"version": "1.2.0"})])
    assert main(["outdated", str(skills), "--index", str(index),
                 "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["any_outdated"] is True
    assert payload["summary"]["outdated"] == 1
    (entry,) = payload["entries"]
    assert entry["name"] == "demo"
    assert entry["status"] == "outdated"
    assert entry["installed_version"] == "1.0.0"
    assert entry["available_version"] == "1.2.0"
    assert entry["checked_via"] == "registry"
    assert entry["source"] == "github:alice/pack/skills/demo"


def test_cli_missing_index_errors(tmp_path, capsys, cli_env):
    skills = installed(tmp_path, source=source_skill(tmp_path))
    assert main(["outdated", str(skills), "--index",
                 str(tmp_path / "nope.json")]) == 1
    assert "registry index not found" in capsys.readouterr().err


def test_cli_unrecorded_outdated_has_no_update_hint(tmp_path, capsys, cli_env):
    skills = installed(tmp_path)
    index = write_index(tmp_path, [("demo", {"version": "2.0.0"})])
    assert main(["outdated", str(skills), "--index", str(index)]) == 1
    out = capsys.readouterr().out
    assert "OUTDATED  demo 1.0.0 -> 2.0.0 (from registry)" in out
    assert "skillpack update demo" not in out
    assert "not in the lockfile" in out
