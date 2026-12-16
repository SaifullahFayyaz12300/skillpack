import json
import os
import stat
import zipfile

import pytest

from skillpack.bundle import (
    MANIFEST_FILENAME,
    export_bundle,
    import_bundle,
)
from skillpack.cli import main
from skillpack.core import SkillpackError
from skillpack.lockfile import LOCK_FILENAME, read_lock, record_install
from skillpack.validate import validate_skill
from conftest import write_skill


def _library(tmp_path):
    """A skills directory with two valid skills and a lockfile."""
    root = tmp_path / "skills"
    alpha = write_skill(root / "alpha")
    (alpha / "notes.md").write_text("alpha notes\n", encoding="utf-8")
    write_skill(root / "beta")
    record_install(root, "alpha", "github:alice/pack/skills/alpha",
                   version="1.2.0")
    record_install(root, "ghost", "github:alice/pack/skills/ghost")
    return root


def _manifest(archive):
    with zipfile.ZipFile(archive) as zf:
        return json.loads(zf.read(MANIFEST_FILENAME))


def test_export_import_round_trip_restores_lockfile(tmp_path):
    root = _library(tmp_path)
    archive = tmp_path / "backup.zip"
    result = export_bundle(archive, root)
    assert [s.name for s in result.skills] == ["alpha", "beta"]
    assert result.lockfile_included is True
    assert result.skipped == ()

    manifest = _manifest(archive)
    assert manifest["kind"] == "skillpack-bundle"
    assert manifest["skills"] == [
        {"name": "alpha", "source": "github:alice/pack/skills/alpha",
         "version": None},
        {"name": "beta", "source": None, "version": None},
    ]

    target = tmp_path / "restored"
    imported = import_bundle(archive, target)
    assert [p.name for p in imported.installed] == ["alpha", "beta"]
    assert validate_skill(target / "alpha").ok
    assert (target / "alpha" / "notes.md").read_text(
        encoding="utf-8") == "alpha notes\n"
    # Only the exported skills' entries come back: alpha is restored,
    # the stale "ghost" entry and lockless beta are not invented.
    lock = read_lock(target)
    assert list(lock) == ["alpha"]
    assert lock["alpha"].source == "github:alice/pack/skills/alpha"
    assert lock["alpha"].version == "1.2.0"
    assert imported.lockfile_restored == ("alpha",)


def test_export_is_deterministic_and_skips_caches(tmp_path):
    root = _library(tmp_path)
    cache = root / "alpha" / "__pycache__"
    cache.mkdir()
    (cache / "x.cpython-312.pyc").write_bytes(b"\x00")
    git = root / "alpha" / ".git"
    git.mkdir()
    (git / "config").write_text("secret-ish\n", encoding="utf-8")
    (root / "beta" / ".DS_Store").write_bytes(b"junk")
    (root / "stray.txt").write_text("not a skill\n", encoding="utf-8")

    first = export_bundle(tmp_path / "a.zip", root)
    os.utime(root / "alpha" / "SKILL.md", (1_700_000_000, 1_700_000_000))
    second = export_bundle(tmp_path / "b.zip", root)
    assert (tmp_path / "a.zip").read_bytes() == (tmp_path / "b.zip").read_bytes()
    assert first.sha256 == second.sha256
    with zipfile.ZipFile(tmp_path / "a.zip") as zf:
        names = zf.namelist()
    assert names == sorted(names)
    assert not any("__pycache__" in n or ".git" in n or ".DS_Store" in n
                   or "stray" in n for n in names)
    assert LOCK_FILENAME in names and MANIFEST_FILENAME in names


def test_export_skips_invalid_and_reports_them(tmp_path):
    root = _library(tmp_path)
    write_skill(root / "broken", name="wrong-name")
    (root / "not-a-skill").mkdir()
    result = export_bundle(tmp_path / "backup.zip", root)
    assert [s.name for s in result.skills] == ["alpha", "beta"]
    skipped = {s["name"] for s in result.skipped}
    assert skipped == {"broken", "not-a-skill"}
    with zipfile.ZipFile(tmp_path / "backup.zip") as zf:
        assert not any(n.startswith(("broken/", "not-a-skill/"))
                       for n in zf.namelist())


def test_export_refusals(tmp_path):
    root = _library(tmp_path)
    archive = tmp_path / "backup.zip"
    export_bundle(archive, root)
    with pytest.raises(SkillpackError, match="refusing to overwrite"):
        export_bundle(archive, root)
    with pytest.raises(SkillpackError, match="inside the skills directory"):
        export_bundle(root / "inside.zip", root)
    with pytest.raises(SkillpackError, match="not a directory"):
        export_bundle(tmp_path / "x.zip", tmp_path / "missing")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError, match="no valid skills"):
        export_bundle(tmp_path / "x.zip", empty)


def test_import_refuses_overwrite_without_force(tmp_path):
    root = _library(tmp_path)
    archive = tmp_path / "backup.zip"
    export_bundle(archive, root)
    target = tmp_path / "restored"
    import_bundle(archive, target)
    (target / "alpha" / "notes.md").write_text("local edit\n",
                                               encoding="utf-8")
    with pytest.raises(SkillpackError, match="already exists"):
        import_bundle(archive, target)
    # Refusal is all-or-nothing: the local edit survives.
    assert (target / "alpha" / "notes.md").read_text(
        encoding="utf-8") == "local edit\n"
    import_bundle(archive, target, force=True)
    assert (target / "alpha" / "notes.md").read_text(
        encoding="utf-8") == "alpha notes\n"


def _craft(tmp_path, entries, name="evil.zip"):
    archive = tmp_path / name
    with zipfile.ZipFile(archive, "w") as zf:
        for arcname, data in entries:
            zf.writestr(arcname, data)
    return archive


def _manifest_bytes(skills=("alpha",)):
    return json.dumps({
        "format": 1, "kind": "skillpack-bundle", "lockfile": False,
        "skills": [{"name": s, "version": None, "source": None}
                   for s in skills],
    })


@pytest.mark.parametrize("evil", [
    "../evil.txt", "/abs/evil.txt", "alpha/../../evil.txt",
    "C:/evil.txt", "alpha\\evil.txt",
])
def test_import_rejects_unsafe_paths(tmp_path, evil):
    archive = _craft(tmp_path, [
        (MANIFEST_FILENAME, _manifest_bytes()),
        (evil, "boom"),
    ])
    with pytest.raises(SkillpackError, match="unsafe path"):
        import_bundle(archive, tmp_path / "restored")
    assert not (tmp_path / "evil.txt").exists()


def test_import_rejects_symlinks(tmp_path):
    archive = tmp_path / "link.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(MANIFEST_FILENAME, _manifest_bytes())
        info = zipfile.ZipInfo("alpha/link")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(SkillpackError, match="symlink"):
        import_bundle(archive, tmp_path / "restored")


def test_import_rejects_invalid_skill_and_installs_nothing(tmp_path):
    archive = _craft(tmp_path, [
        (MANIFEST_FILENAME, _manifest_bytes(("alpha", "beta"))),
        ("alpha/SKILL.md",
         "---\nname: alpha\ndescription: A useful demo skill for testing "
         "purposes.\n---\n\n# Alpha\n"),
        ("beta/SKILL.md",
         "---\nname: not-beta\ndescription: A useful demo skill for "
         "testing purposes.\n---\n\n# Beta\n"),
    ])
    target = tmp_path / "restored"
    with pytest.raises(SkillpackError, match="invalid skill 'beta'"):
        import_bundle(archive, target)
    assert not (target / "alpha").exists()  # valid one not installed either


def test_import_rejects_manifest_mismatch_and_non_bundles(tmp_path):
    mismatch = _craft(tmp_path, [
        (MANIFEST_FILENAME, _manifest_bytes(("alpha",))),
        ("beta/SKILL.md", "x"),
    ], name="mismatch.zip")
    with pytest.raises(SkillpackError, match="does not match"):
        import_bundle(mismatch, tmp_path / "restored")

    no_manifest = _craft(tmp_path, [("alpha/SKILL.md", "x")],
                         name="plain.zip")
    with pytest.raises(SkillpackError, match="manifest"):
        import_bundle(no_manifest, tmp_path / "restored")

    not_zip = tmp_path / "nope.zip"
    not_zip.write_text("hello", encoding="utf-8")
    with pytest.raises(SkillpackError, match="not a zip"):
        import_bundle(not_zip, tmp_path / "restored")
    with pytest.raises(SkillpackError, match="not found"):
        import_bundle(tmp_path / "missing.zip", tmp_path / "restored")


def test_import_merges_with_existing_lockfile(tmp_path):
    root = _library(tmp_path)
    archive = tmp_path / "backup.zip"
    export_bundle(archive, root)
    target = tmp_path / "restored"
    write_skill(target / "mine")
    record_install(target, "mine", "/home/me/mine")
    import_bundle(archive, target)
    lock = read_lock(target)
    assert lock["mine"].source == "/home/me/mine"
    assert lock["alpha"].source == "github:alice/pack/skills/alpha"


def test_cli_export_import_json(tmp_path, capsys):
    root = _library(tmp_path)
    archive = tmp_path / "backup.zip"
    assert main(["export", str(archive), "--directory", str(root),
                 "--json"]) == 0
    exported = json.loads(capsys.readouterr().out)
    assert [s["name"] for s in exported["skills"]] == ["alpha", "beta"]
    assert exported["sha256"]

    target = tmp_path / "restored"
    assert main(["import", str(archive), "--target", str(target),
                 "--json"]) == 0
    imported = json.loads(capsys.readouterr().out)
    assert imported["lockfile_restored"] == ["alpha"]
    assert (target / "beta" / "SKILL.md").is_file()
    # Second import without --force fails cleanly through the CLI.
    assert main(["import", str(archive), "--target", str(target)]) == 1
    assert "already exists" in capsys.readouterr().err
