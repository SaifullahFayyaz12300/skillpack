import zipfile

import pytest

from skillpack.core import SkillpackError
from skillpack.pack import pack_skill, unpack_skill
from skillpack.validate import validate_skill


def test_pack_unpack_round_trip(tmp_path, make_skill, monkeypatch):
    skill = make_skill("demo")
    (skill / "data.txt").write_text("payload", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    archive = pack_skill(skill)
    assert archive.name == "demo.skillpack.zip"
    assert archive.is_file()

    dest = unpack_skill(archive, tmp_path / "installed")
    assert dest == tmp_path / "installed" / "demo"
    assert validate_skill(dest).ok
    assert (dest / "data.txt").read_text(encoding="utf-8") == "payload"


def test_pack_refuses_invalid_skill(tmp_path, make_skill):
    skill = make_skill("demo", name="wrong")
    with pytest.raises(SkillpackError, match="invalid skill"):
        pack_skill(skill, output=tmp_path / "out.skillpack.zip")


def test_pack_refuses_overwrite(tmp_path, make_skill):
    skill = make_skill("demo")
    out = tmp_path / "demo.skillpack.zip"
    pack_skill(skill, output=out)
    with pytest.raises(SkillpackError, match="refusing to overwrite"):
        pack_skill(skill, output=out)


def test_unpack_refuses_overwrite_without_force(tmp_path, make_skill):
    skill = make_skill("demo")
    archive = pack_skill(skill, output=tmp_path / "demo.skillpack.zip")
    target = tmp_path / "installed"
    unpack_skill(archive, target)
    with pytest.raises(SkillpackError, match="already exists"):
        unpack_skill(archive, target)
    dest = unpack_skill(archive, target, force=True)
    assert validate_skill(dest).ok


def test_unpack_rejects_traversal_paths(tmp_path):
    archive = tmp_path / "evil.skillpack.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../evil.txt", "boom")
    with pytest.raises(SkillpackError, match="unsafe path"):
        unpack_skill(archive, tmp_path / "installed")


def test_unpack_rejects_multiple_top_level_folders(tmp_path):
    archive = tmp_path / "multi.skillpack.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("one/SKILL.md", "x")
        zf.writestr("two/SKILL.md", "x")
    with pytest.raises(SkillpackError, match="exactly one top-level"):
        unpack_skill(archive, tmp_path / "installed")
