"""Tests for `skillpack remove` (core.remove_skill + lockfile cleanup)."""

import json

import pytest

from skillpack.cli import main
from skillpack.core import SkillpackError, remove_skill
from skillpack.lockfile import forget_install, read_lock, record_install


def _install(make_skill, tmp_path, name="demo"):
    src = make_skill(name)
    target = tmp_path / "skills"
    target.mkdir(exist_ok=True)
    import shutil
    shutil.copytree(src, target / name)
    record_install(target, name, f"github:alice/pack/skills/{name}",
                   version="1.0.0")
    return target


def test_remove_deletes_folder_and_lock_entry(make_skill, tmp_path, capsys):
    target = _install(make_skill, tmp_path)
    assert main(["remove", "demo", "--target", str(target)]) == 0
    assert not (target / "demo").exists()
    assert read_lock(target) == {}
    assert "removed: demo (was from github:alice/pack/skills/demo)" \
        in capsys.readouterr().out


def test_remove_dry_run_deletes_nothing(make_skill, tmp_path, capsys):
    target = _install(make_skill, tmp_path)
    assert main(["remove", "demo", "--target", str(target),
                 "--dry-run"]) == 0
    assert (target / "demo").is_dir()
    assert "demo" in read_lock(target)
    assert "would remove: demo" in capsys.readouterr().out


def test_remove_unknown_name_fails_but_others_still_go(
        make_skill, tmp_path, capsys):
    target = _install(make_skill, tmp_path)
    assert main(["remove", "nope", "demo", "--target", str(target)]) == 1
    assert not (target / "demo").exists()
    assert "FAIL  nope" in capsys.readouterr().err


def test_remove_orphan_lock_entry(make_skill, tmp_path, capsys):
    target = tmp_path / "skills"
    target.mkdir()
    record_install(target, "ghost", "github:alice/pack/skills/ghost")
    assert main(["remove", "ghost", "--target", str(target)]) == 0
    assert read_lock(target) == {}
    assert "lockfile entry only" in capsys.readouterr().out


def test_remove_json_report(make_skill, tmp_path, capsys):
    target = _install(make_skill, tmp_path)
    assert main(["remove", "demo", "--target", str(target), "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["name"] == "demo" and rows[0]["removed"] is True
    assert rows[0]["source"] == "github:alice/pack/skills/demo"


def test_remove_refuses_paths_and_non_skills(tmp_path):
    target = tmp_path / "skills"
    (target / "notes").mkdir(parents=True)
    (target / "notes" / "readme.txt").write_text("keep me")
    for bad in ["../notes", "a/b", ".", "..", ""]:
        with pytest.raises(SkillpackError):
            remove_skill(bad, target)
    with pytest.raises(SkillpackError, match="not a skill"):
        remove_skill("notes", target)
    assert (target / "notes" / "readme.txt").exists()


def test_remove_refuses_symlink(make_skill, tmp_path):
    src = make_skill("demo")
    target = tmp_path / "skills"
    target.mkdir()
    (target / "demo").symlink_to(src, target_is_directory=True)
    with pytest.raises(SkillpackError, match="symlink"):
        remove_skill("demo", target)
    assert (src / "SKILL.md").exists()


def test_remove_invalid_skill_still_works(tmp_path):
    target = tmp_path / "skills"
    broken = target / "broken"
    broken.mkdir(parents=True)
    (broken / "SKILL.md").write_text("no frontmatter at all")
    assert remove_skill("broken", target) == broken
    assert not broken.exists()


def test_forget_install_reports_whether_entry_existed(tmp_path):
    record_install(tmp_path, "demo", "/x/demo")
    assert forget_install(tmp_path, "demo") is True
    assert forget_install(tmp_path, "demo") is False
