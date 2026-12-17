"""Tests for `skillpack rename` (rename.rename_skill + lockfile move)."""

import json
import shutil

import pytest

import skillpack.rename as rename_module
from skillpack.cli import main
from skillpack.core import SkillpackError
from skillpack.lockfile import read_lock, record_install, rename_install
from skillpack.rename import rename_skill
from skillpack.validate import validate_skill


def _install(make_skill, tmp_path, name="demo", record=True):
    src = make_skill(name)
    target = tmp_path / "skills"
    target.mkdir(exist_ok=True)
    shutil.copytree(src, target / name)
    if record:
        record_install(target, name, f"github:alice/pack/skills/{name}",
                       version="1.0.0")
    return target


def test_rename_moves_folder_frontmatter_and_lock_entry(
        make_skill, tmp_path):
    target = _install(make_skill, tmp_path)
    before = read_lock(target)["demo"]
    result = rename_skill("demo", "demo-renamed", target)
    assert not (target / "demo").exists()
    assert (target / "demo-renamed" / "SKILL.md").is_file()
    assert result.old_name == "demo" and result.new_name == "demo-renamed"
    assert result.new_path == target / "demo-renamed"
    assert result.recorded and result.dry_run is False
    # Frontmatter agrees with the folder, so the skill still validates.
    checked = validate_skill(target / "demo-renamed")
    assert checked.ok and checked.name == "demo-renamed"
    # Lockfile entry moved, keeping source/version/installed_at.
    lock = read_lock(target)
    assert list(lock) == ["demo-renamed"]
    moved = lock["demo-renamed"]
    assert moved.source == before.source
    assert moved.version == before.version == "1.0.0"
    assert moved.installed_at == before.installed_at
    assert result.lock_entry == moved


def test_rename_preserves_rest_of_skill_md(make_skill, tmp_path):
    target = _install(make_skill, tmp_path)
    original = (target / "demo" / "SKILL.md").read_text()
    rename_skill("demo", "better-demo", target)
    renamed = (target / "better-demo" / "SKILL.md").read_text()
    assert renamed == original.replace("name: demo", "name: better-demo")


@pytest.mark.parametrize("quoted", ['"demo"', "'demo'"])
def test_rename_preserves_quoted_name(tmp_path, quoted):
    target = tmp_path / "skills"
    folder = target / "demo"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {quoted}\n"
        "description: A useful demo skill for testing purposes.\n"
        "---\n\n# Demo\n\nname: demo in the body stays put.\n")
    rename_skill("demo", "better-demo", target)
    text = (target / "better-demo" / "SKILL.md").read_text()
    quote = quoted[0]
    assert f"name: {quote}better-demo{quote}\n" in text
    assert "name: demo in the body stays put." in text
    assert validate_skill(target / "better-demo").ok


def test_rename_dry_run_changes_nothing(make_skill, tmp_path, capsys):
    target = _install(make_skill, tmp_path)
    original = (target / "demo" / "SKILL.md").read_text()
    assert main(["rename", "demo", "better-demo", "--target",
                 str(target), "--dry-run"]) == 0
    assert "would rename: demo -> better-demo" in capsys.readouterr().out
    assert (target / "demo" / "SKILL.md").read_text() == original
    assert not (target / "better-demo").exists()
    assert list(read_lock(target)) == ["demo"]


def test_rename_new_name_taken_by_folder(make_skill, tmp_path):
    target = _install(make_skill, tmp_path)
    _install(make_skill, tmp_path, name="taken")
    with pytest.raises(SkillpackError, match="already exists"):
        rename_skill("demo", "taken", target)
    assert (target / "demo").is_dir() and (target / "taken").is_dir()
    assert sorted(read_lock(target)) == ["demo", "taken"]


def test_rename_new_name_taken_by_lockfile_only(make_skill, tmp_path):
    target = _install(make_skill, tmp_path)
    record_install(target, "ghost", "github:alice/pack/skills/ghost")
    with pytest.raises(SkillpackError, match="already in the lockfile"):
        rename_skill("demo", "ghost", target)
    assert (target / "demo").is_dir()
    assert sorted(read_lock(target)) == ["demo", "ghost"]


@pytest.mark.parametrize("bad", [
    "Demo", "demo_skill", "-demo", "demo-", "demo--x", "9demo",
    "demo/x", "../demo", "", "demo name", ".demo",
])
def test_rename_rejects_non_portable_new_name(make_skill, tmp_path, bad):
    target = _install(make_skill, tmp_path)
    with pytest.raises(SkillpackError, match="not a portable skill name"):
        rename_skill("demo", bad, target)
    assert (target / "demo").is_dir()


def test_rename_missing_old(make_skill, tmp_path, capsys):
    target = _install(make_skill, tmp_path)
    with pytest.raises(SkillpackError, match="no installed skill 'nope'"):
        rename_skill("nope", "better-demo", target)
    assert main(["rename", "nope", "better-demo",
                 "--target", str(target)]) == 1
    assert "no installed skill 'nope'" in capsys.readouterr().err


def test_rename_refuses_paths_and_non_skills(tmp_path):
    target = tmp_path / "skills"
    (target / "notes").mkdir(parents=True)
    (target / "notes" / "readme.txt").write_text("keep me")
    for bad in ["../notes", "a/b", ".", "..", ""]:
        with pytest.raises(SkillpackError, match="not a skill name"):
            rename_skill(bad, "better-notes", target)
    with pytest.raises(SkillpackError, match="not a skill"):
        rename_skill("notes", "better-notes", target)
    assert (target / "notes" / "readme.txt").exists()
    assert not (target / "better-notes").exists()


def test_rename_refuses_symlink(make_skill, tmp_path):
    src = make_skill("demo")
    target = tmp_path / "skills"
    target.mkdir()
    (target / "demo").symlink_to(src, target_is_directory=True)
    with pytest.raises(SkillpackError, match="symlink"):
        rename_skill("demo", "better-demo", target)
    assert (target / "demo").is_symlink()
    assert (src / "SKILL.md").exists()


def test_rename_same_name_refused(make_skill, tmp_path):
    target = _install(make_skill, tmp_path)
    with pytest.raises(SkillpackError, match="already named that"):
        rename_skill("demo", "demo", target)


def test_rename_unrecorded_skill(make_skill, tmp_path):
    target = _install(make_skill, tmp_path, record=False)
    result = rename_skill("demo", "better-demo", target)
    assert result.recorded is False and result.source is None
    assert (target / "better-demo" / "SKILL.md").is_file()
    assert validate_skill(target / "better-demo").ok
    assert read_lock(target) == {}


def test_rename_broken_frontmatter_refused_unchanged(tmp_path):
    target = tmp_path / "skills"
    folder = target / "broken"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("no frontmatter at all")
    with pytest.raises(SkillpackError, match="does not parse"):
        rename_skill("broken", "fixed", target)
    assert (target / "broken" / "SKILL.md").exists()
    assert not (target / "fixed").exists()


def test_rename_rolls_back_when_frontmatter_write_fails(
        make_skill, tmp_path, monkeypatch):
    target = _install(make_skill, tmp_path)
    original = (target / "demo" / "SKILL.md").read_text()
    real_write = rename_module._write_text
    calls = []

    def fail_once(path, text):
        calls.append(path)
        if len(calls) == 1:
            raise OSError("disk full")
        return real_write(path, text)

    monkeypatch.setattr(rename_module, "_write_text", fail_once)
    with pytest.raises(SkillpackError, match="rolled back"):
        rename_skill("demo", "better-demo", target)
    assert (target / "demo" / "SKILL.md").read_text() == original
    assert not (target / "better-demo").exists()
    assert list(read_lock(target)) == ["demo"]


def test_rename_cli_and_json(make_skill, tmp_path, capsys):
    target = _install(make_skill, tmp_path)
    assert main(["rename", "demo", "better-demo", "--target",
                 str(target), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["old_name"] == "demo"
    assert report["new_name"] == "better-demo"
    assert report["renamed"] is True and report["dry_run"] is False
    assert report["recorded"] is True
    assert report["source"] == "github:alice/pack/skills/demo"
    assert report["version"] == "1.0.0"
    assert report["new_path"] == str(target / "better-demo")
    assert (target / "better-demo").is_dir()

    assert main(["rename", "better-demo", "best-demo",
                 "--target", str(target)]) == 0
    assert "renamed: better-demo -> best-demo " \
        "(from github:alice/pack/skills/demo)" in capsys.readouterr().out


def test_rename_install_lockfile_helper(tmp_path):
    record_install(tmp_path, "demo", "/x/demo", version="2.0.0")
    before = read_lock(tmp_path)["demo"]
    moved = rename_install(tmp_path, "demo", "better-demo")
    assert moved.name == "better-demo"
    assert (moved.source, moved.version, moved.installed_at) == \
        (before.source, before.version, before.installed_at)
    assert rename_install(tmp_path, "unrecorded", "other") is None
    with pytest.raises(SkillpackError, match="already in the lockfile"):
        rename_install(tmp_path, "other", "better-demo")
