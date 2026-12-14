import zipfile

import pytest

from skillpack.core import SkillpackError
from skillpack.pack import archive_sha256, inspect_archive, pack_skill, unpack_skill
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


def test_pack_is_deterministic(tmp_path, make_skill):
    import os
    skill = make_skill("demo")
    (skill / "data.txt").write_text("payload", encoding="utf-8")
    first = pack_skill(skill, output=tmp_path / "a.skillpack.zip")
    # Different mtimes must not change the archive bytes.
    os.utime(skill / "SKILL.md", (1_700_000_000, 1_700_000_000))
    os.utime(skill / "data.txt", (1_600_000_000, 1_600_000_000))
    second = pack_skill(skill, output=tmp_path / "b.skillpack.zip")
    assert first.read_bytes() == second.read_bytes()
    assert archive_sha256(first) == archive_sha256(second)


def test_pack_excludes_caches(tmp_path, make_skill):
    skill = make_skill("demo")
    cache = skill / "__pycache__"
    cache.mkdir()
    (cache / "x.cpython-312.pyc").write_bytes(b"\x00")
    (skill / ".DS_Store").write_bytes(b"junk")
    archive = pack_skill(skill, output=tmp_path / "demo.skillpack.zip")
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
    assert names == ["demo/SKILL.md"]


def test_inspect_archive(tmp_path, make_skill):
    skill = make_skill("demo")
    (skill / "data.txt").write_text("payload", encoding="utf-8")
    archive = pack_skill(skill, output=tmp_path / "demo.skillpack.zip")
    info = inspect_archive(archive)
    assert info.name == "demo"
    assert "demo skill" in info.description
    assert [n for n, _s in info.files] == ["demo/SKILL.md", "demo/data.txt"]
    assert info.total_size == sum(s for _n, s in info.files)
    assert info.sha256 == archive_sha256(archive)
    assert info.to_dict()["name"] == "demo"


def test_inspect_rejects_bad_archives(tmp_path):
    not_zip = tmp_path / "nope.skillpack.zip"
    not_zip.write_text("hello", encoding="utf-8")
    with pytest.raises(SkillpackError, match="not a zip"):
        inspect_archive(not_zip)
    no_skill = tmp_path / "empty.skillpack.zip"
    with zipfile.ZipFile(no_skill, "w") as zf:
        zf.writestr("demo/readme.txt", "x")
    with pytest.raises(SkillpackError, match="no demo/SKILL.md"):
        inspect_archive(no_skill)
    with pytest.raises(SkillpackError, match="not found"):
        inspect_archive(tmp_path / "missing.skillpack.zip")
