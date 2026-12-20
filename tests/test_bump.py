"""Tests for bump: step a skill's version, frontmatter + lockfile.

Only the ``version:`` line changes (spacing, quoting, comments, line
endings, body preserved); a recorded install's lockfile version and
SKILL.md hash move with it so ``verify`` stays clean, while other
files' hashes are untouched so pre-existing drift still shows.
"""

import json

import pytest

from skillpack import (SkillpackError, bump_skill, bump_skills,
                       bump_version, pin_skill, validate_skill,
                       verify_library)
from skillpack.cli import main
from skillpack.lockfile import LOCK_FILENAME, read_lock


@pytest.fixture(autouse=True)
def no_default_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("SKILLPACK_REGISTRY",
                       str(tmp_path / "no-such-registry.json"))


def write_skill(folder, version="1.2.3", body="# Demo\n\nDo the thing.\n",
                extra=""):
    folder.mkdir(parents=True, exist_ok=True)
    version_line = f"version: {version}\n" if version is not None else ""
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\n"
        "description: A useful demo skill for testing purposes.\n"
        f"{version_line}{extra}---\n\n{body}",
        encoding="utf-8")
    return folder


def install(tmp_path, name="alpha", version="1.2.3", target=None):
    source = write_skill(tmp_path / "src" / name, version)
    target = target or (tmp_path / "installed")
    assert main(["install", str(source), "--target", str(target)]) == 0
    return source, target


def declared(target, name="alpha"):
    return validate_skill(target / name).version


def test_bump_version_math():
    assert bump_version("1.2.3", "patch") == "1.2.4"
    assert bump_version("1.2.3", "minor") == "1.3.0"
    assert bump_version("1.2.3", "major") == "2.0.0"
    assert bump_version("0.0.9") == "0.0.10"  # default part is patch
    with pytest.raises(SkillpackError, match="not a version part"):
        bump_version("1.2.3", "epoch")
    with pytest.raises(SkillpackError, match="not MAJOR"):
        bump_version("1.2", "patch")
    with pytest.raises(SkillpackError, match="not MAJOR"):
        bump_version("1.2.3-beta", "patch")


def test_patch_minor_major_and_default(tmp_path, capsys):
    _source, target = install(tmp_path)
    capsys.readouterr()
    # No part named: patch.
    assert main(["bump", "alpha", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "bumped: alpha v1.2.3 -> v1.2.4" in out
    assert "summary: 1 bumped, 0 failed" in out
    assert declared(target) == "1.2.4"
    assert main(["bump", "alpha", "minor",
                 "--target", str(target)]) == 0
    capsys.readouterr()
    assert declared(target) == "1.3.0"
    result = bump_skill("alpha", target, part="major")
    assert (result.status, result.old_version, result.new_version,
            result.part, result.ok) == \
        ("bumped", "1.3.0", "2.0.0", "major", True)
    assert declared(target) == "2.0.0"
    assert validate_skill(target / "alpha").ok


def test_set_explicit_version(tmp_path, capsys):
    _source, target = install(tmp_path)
    capsys.readouterr()
    assert main(["bump", "alpha", "--set", "3.0.0",
                 "--target", str(target)]) == 0
    assert "set: alpha v1.2.3 -> v3.0.0" in capsys.readouterr().out
    assert declared(target) == "3.0.0"
    # Setting lower is allowed (correcting a bad release) but noted.
    result = bump_skill("alpha", target, set_version="2.9.9")
    assert result.status == "set" and result.part == "set"
    assert "lower" in result.detail
    assert declared(target) == "2.9.9"


def test_set_inserts_missing_version_line(tmp_path):
    target = tmp_path / "installed"
    write_skill(target / "alpha", version=None)
    result = bump_skill("alpha", target, set_version="0.1.0")
    assert result.old_version is None
    assert "inserted" in result.detail
    text = (target / "alpha" / "SKILL.md").read_text()
    assert ("description: A useful demo skill for testing purposes.\n"
            "version: 0.1.0\n---") in text
    assert declared(target) == "0.1.0"
    assert validate_skill(target / "alpha").ok


def test_missing_version_without_set_errors(tmp_path, capsys):
    target = tmp_path / "installed"
    write_skill(target / "alpha", version=None)
    with pytest.raises(SkillpackError, match="declares no version"):
        bump_skill("alpha", target)
    assert main(["bump", "alpha", "--target", str(target)]) == 1
    assert "--set 0.1.0" in capsys.readouterr().err
    assert "version:" not in (target / "alpha" / "SKILL.md").read_text()


def test_invalid_declared_version_errors_but_set_replaces(tmp_path):
    target = tmp_path / "installed"
    write_skill(target / "alpha", version="1.2.3-beta")
    with pytest.raises(SkillpackError, match="not MAJOR"):
        bump_skill("alpha", target, part="patch")
    result = bump_skill("alpha", target, set_version="1.2.3")
    assert (result.old_version, result.new_version) == \
        ("1.2.3-beta", "1.2.3")


def test_invalid_or_noop_set_refused(tmp_path):
    _source, target = install(tmp_path)
    for bad in ("1.2", "v1.2.3", "1.2.3-rc1", "latest"):
        with pytest.raises(SkillpackError, match="not a version to set"):
            bump_skill("alpha", target, set_version=bad)
    with pytest.raises(SkillpackError, match="already at version"):
        bump_skill("alpha", target, set_version="1.2.3")
    assert declared(target) == "1.2.3"  # nothing moved


def test_dry_run_writes_nothing(tmp_path, capsys):
    _source, target = install(tmp_path)
    skill_bytes = (target / "alpha" / "SKILL.md").read_bytes()
    lock_bytes = (target / LOCK_FILENAME).read_bytes()
    capsys.readouterr()
    assert main(["bump", "alpha", "major", "--target", str(target),
                 "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would bump: alpha v1.2.3 -> v2.0.0" in out
    assert "dry run: nothing written" in out
    result = bump_skill("alpha", target, set_version="9.9.9",
                        dry_run=True)
    assert result.dry_run is True and result.new_version == "9.9.9"
    assert (target / "alpha" / "SKILL.md").read_bytes() == skill_bytes
    assert (target / LOCK_FILENAME).read_bytes() == lock_bytes


def test_lockfile_version_and_hash_updated_verify_clean(tmp_path):
    _source, target = install(tmp_path)
    (target / "alpha" / "notes.txt").write_text("keep me\n")
    # Re-record so notes.txt is part of the baseline too.
    from skillpack import record_install
    record_install(target, "alpha", str(_source), version="1.2.3")
    before = read_lock(target)["alpha"]
    bump_skill("alpha", target, part="minor")
    entry = read_lock(target)["alpha"]
    assert entry.version == "1.3.0"
    assert entry.source == before.source
    assert entry.installed_at == before.installed_at
    assert entry.files["SKILL.md"] != before.files["SKILL.md"]
    assert entry.files["notes.txt"] == before.files["notes.txt"]
    report = verify_library(target, names=["alpha"])
    assert report.entries[0].status == "ok"
    assert report.any_modified is False


def test_bump_does_not_bless_other_drift(tmp_path):
    _source, target = install(tmp_path)
    (target / "alpha" / "extra.txt").write_text("dropped in by hand\n")
    bump_skill("alpha", target)
    report = verify_library(target, names=["alpha"])
    [entry] = report.entries
    assert entry.status == "modified"
    assert entry.added == ["extra.txt"]
    assert entry.changed == []  # the bump itself is not drift


def test_pin_and_source_preserved(tmp_path):
    _source, target = install(tmp_path)
    pin_skill("alpha", target)
    result = bump_skill("alpha", target)
    assert result.recorded is True and result.pinned is True
    assert "pin kept" in result.detail
    entry = read_lock(target)["alpha"]
    assert entry.pinned is True and entry.version == "1.2.4"
    assert entry.source == str(_source)


def test_unrecorded_skill_bumps_and_stays_unrecorded(tmp_path):
    target = tmp_path / "installed"
    write_skill(target / "alpha")
    result = bump_skill("alpha", target)
    assert result.recorded is False
    assert "no lockfile entry" in result.detail
    assert declared(target) == "1.2.4"
    assert not (target / LOCK_FILENAME).exists()


def test_batch_partial_failure_and_json(tmp_path, capsys):
    _source, target = install(tmp_path)
    install(tmp_path, "beta", version="0.1.0", target=target)
    capsys.readouterr()
    code = main(["bump", "alpha", "nope", "beta", "minor",
                 "--target", str(target), "--json"])
    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is False
    assert payload["summary"] == {"total": 3, "bumped": 2, "failed": 1}
    by_name = {r["name"]: r for r in payload["results"]}
    assert by_name["alpha"]["new_version"] == "1.3.0"
    assert by_name["beta"]["new_version"] == "0.2.0"
    assert by_name["nope"]["status"] == "failed"
    assert by_name["nope"]["ok"] is False
    assert "no installed skill" in by_name["nope"]["error"]
    assert declared(target, "beta") == "0.2.0"


def test_set_with_batch_or_part_is_usage_error(tmp_path, capsys):
    _source, target = install(tmp_path)
    install(tmp_path, "beta", target=target)
    before = (target / "alpha" / "SKILL.md").read_bytes()
    capsys.readouterr()
    assert main(["bump", "alpha", "beta", "--set", "2.0.0",
                 "--target", str(target)]) == 2
    assert "one skill at a time" in capsys.readouterr().err
    assert main(["bump", "alpha", "major", "--set", "2.0.0",
                 "--target", str(target)]) == 2
    assert "not both" in capsys.readouterr().err
    with pytest.raises(SkillpackError, match="one skill at a time"):
        bump_skills(["alpha", "beta"], target, set_version="2.0.0")
    assert (target / "alpha" / "SKILL.md").read_bytes() == before


def test_refuses_traversal_missing_and_no_skill_md(tmp_path):
    target = tmp_path / "installed"
    write_skill(target / "alpha")
    (target / "hollow").mkdir(parents=True)
    with pytest.raises(SkillpackError, match="not a skill name"):
        bump_skill("../alpha", target)
    with pytest.raises(SkillpackError, match="no installed skill"):
        bump_skill("nope", target)
    with pytest.raises(SkillpackError, match="no SKILL.md"):
        bump_skill("hollow", target)


def test_refuses_symlinked_folder(tmp_path):
    real = write_skill(tmp_path / "elsewhere" / "alpha")
    target = tmp_path / "installed"
    target.mkdir()
    (target / "alpha").symlink_to(real, target_is_directory=True)
    with pytest.raises(SkillpackError, match="symlink"):
        bump_skill("alpha", target)
    assert declared(tmp_path / "elsewhere") == "1.2.3"


def test_body_and_other_fields_preserved_exactly(tmp_path):
    target = tmp_path / "installed"
    folder = target / "alpha"
    folder.mkdir(parents=True)
    original = (
        "---\n"
        "name: alpha\n"
        "description: A useful demo skill for testing purposes.\n"
        "author: Ada\n"
        'version:   "1.2.3"   # the good one\n'
        "---\n"
        "\n"
        "# Demo\n"
        "\n"
        "version: 9.9.9 in the body is just text.\n"
        "Trailing spaces kept.   \n")
    (folder / "SKILL.md").write_bytes(original.encode())
    bump_skill("alpha", target, part="patch")
    expected = original.replace('"1.2.3"', '"1.2.4"')
    assert (folder / "SKILL.md").read_bytes() == expected.encode()


def test_crlf_line_endings_preserved(tmp_path):
    target = tmp_path / "installed"
    folder = target / "alpha"
    folder.mkdir(parents=True)
    original = ("---\r\nname: alpha\r\n"
                "description: A useful demo skill for testing "
                "purposes.\r\nversion: 1.2.3\r\n---\r\n\r\n"
                "# Demo\r\n")
    (folder / "SKILL.md").write_bytes(original.encode())
    bump_skill("alpha", target)
    assert (folder / "SKILL.md").read_bytes() == \
        original.replace("1.2.3", "1.2.4").encode()


def test_invalid_for_other_reasons_still_bumps(tmp_path):
    # Short description and a name/folder mismatch are validation
    # errors, but neither blocks fixing the version.
    target = tmp_path / "installed"
    folder = target / "alpha"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: other\ndescription: short\nversion: 1.0.0\n"
        "---\n\n# Demo\n", encoding="utf-8")
    assert not validate_skill(folder).ok
    result = bump_skill("alpha", target)
    assert result.new_version == "1.0.1"
    assert "version: 1.0.1" in (folder / "SKILL.md").read_text()


def test_corrupt_lockfile_refuses_before_writing(tmp_path):
    target = tmp_path / "installed"
    write_skill(target / "alpha")
    (target / LOCK_FILENAME).write_text("{not json", encoding="utf-8")
    before = (target / "alpha" / "SKILL.md").read_bytes()
    with pytest.raises(SkillpackError, match="lockfile"):
        bump_skill("alpha", target)
    assert (target / "alpha" / "SKILL.md").read_bytes() == before
