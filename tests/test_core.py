import pytest

from skillpack.core import SkillpackError, init_skill, install_skill, list_skills
from skillpack.validate import validate_skill


def test_init_scaffolds_skill(tmp_path):
    folder = init_skill(tmp_path / "my-skill")
    skill_file = folder / "SKILL.md"
    assert skill_file.is_file()
    text = skill_file.read_text(encoding="utf-8")
    assert "name: my-skill" in text
    assert "## Instructions" in text
    # The scaffold's TODO description is long enough to validate structurally;
    # the point is the shape is right from the start.
    assert validate_skill(folder).name == "my-skill"


def test_init_refuses_overwrite(tmp_path):
    init_skill(tmp_path / "my-skill")
    with pytest.raises(SkillpackError, match="refusing to overwrite"):
        init_skill(tmp_path / "my-skill")


def test_init_name_must_match_folder(tmp_path):
    with pytest.raises(SkillpackError, match="must match folder name"):
        init_skill(tmp_path / "my-skill", name="other")


def test_list_skills_reports_valid_and_invalid(tmp_path, make_skill):
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    from conftest import write_skill

    write_skill(skills_dir / "alpha")
    write_skill(skills_dir / "beta", name="wrong")
    (skills_dir / "README.txt").write_text("not a skill", encoding="utf-8")

    infos = list_skills(skills_dir)
    assert [i.path.name for i in infos] == ["alpha", "beta"]
    assert infos[0].result.ok and infos[0].description
    assert not infos[1].result.ok


def test_list_missing_directory_raises(tmp_path):
    with pytest.raises(SkillpackError, match="not a directory"):
        list_skills(tmp_path / "nope")


def test_install_copies_skill(tmp_path, make_skill):
    skill = make_skill("demo")
    (skill / "notes.txt").write_text("extra", encoding="utf-8")
    dest = install_skill(skill, tmp_path / "installed")
    assert dest == tmp_path / "installed" / "demo"
    assert (dest / "SKILL.md").is_file()
    assert (dest / "notes.txt").read_text(encoding="utf-8") == "extra"


def test_install_refuses_overwrite_without_force(tmp_path, make_skill):
    skill = make_skill("demo")
    target = tmp_path / "installed"
    install_skill(skill, target)
    with pytest.raises(SkillpackError, match="already exists"):
        install_skill(skill, target)
    # With force it replaces.
    dest = install_skill(skill, target, force=True)
    assert (dest / "SKILL.md").is_file()


def test_install_refuses_invalid_skill(tmp_path, make_skill):
    skill = make_skill("demo", name="wrong")
    with pytest.raises(SkillpackError, match="invalid skill"):
        install_skill(skill, tmp_path / "installed")


def test_init_from_copies_and_renames(tmp_path, make_skill):
    source = make_skill("demo")
    (source / "guide.md").write_text("guide", encoding="utf-8")
    (source / "__pycache__").mkdir()
    (source / "__pycache__" / "x.pyc").write_bytes(b"junk")
    folder = init_skill(tmp_path / "demo-two", from_skill=source)
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    assert "name: demo-two" in text
    assert (folder / "guide.md").is_file()
    assert not (folder / "__pycache__").exists()
    assert validate_skill(folder).ok


def test_init_from_resets_version(tmp_path):
    source = tmp_path / "demo"
    source.mkdir()
    (source / "SKILL.md").write_text(
        "---\nname: demo\ndescription: A useful demo skill for testing.\n"
        "version: 3.2.1\n---\n\n# Demo\n\nversion: keep-this-line\n",
        encoding="utf-8")
    folder = init_skill(tmp_path / "copy", from_skill=source)
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    assert "version: 0.1.0" in text
    assert "version: keep-this-line" in text  # body untouched


def test_init_from_refuses_invalid_source(tmp_path, make_skill):
    source = make_skill("demo", name="wrong")
    with pytest.raises(SkillpackError, match="invalid skill"):
        init_skill(tmp_path / "copy", from_skill=source)
    assert not (tmp_path / "copy").exists()
