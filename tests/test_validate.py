from pathlib import Path

from skillpack.validate import validate_skill

EXAMPLES = Path(__file__).parent.parent / "examples"


def test_valid_skill_passes(make_skill):
    result = validate_skill(make_skill("demo"))
    assert result.ok
    assert result.name == "demo"
    assert result.description


def test_missing_directory_fails(tmp_path):
    result = validate_skill(tmp_path / "nope")
    assert not result.ok
    assert "not a directory" in result.errors[0]


def test_missing_skill_file_fails(tmp_path):
    folder = tmp_path / "empty"
    folder.mkdir()
    result = validate_skill(folder)
    assert not result.ok
    assert "missing SKILL.md" in result.errors[0]


def test_name_mismatch_fails(make_skill):
    result = validate_skill(make_skill("demo", name="other"))
    assert not result.ok
    assert any("does not match folder name" in e for e in result.errors)


def test_short_description_fails(make_skill):
    result = validate_skill(make_skill("demo", description="Too short."))
    assert not result.ok
    assert any("too short" in e for e in result.errors)


def test_missing_description_fails(tmp_path):
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "SKILL.md").write_text("---\nname: demo\n---\n\nBody.\n", encoding="utf-8")
    result = validate_skill(folder)
    assert not result.ok
    assert any("missing a 'description'" in e for e in result.errors)


def test_broken_relative_link_fails(make_skill):
    skill = make_skill("demo", body="# Demo\n\nSee [guide](docs/guide.md).\n")
    result = validate_skill(skill)
    assert not result.ok
    assert any("broken relative reference" in e for e in result.errors)


def test_existing_relative_link_and_external_links_pass(make_skill):
    skill = make_skill(
        "demo",
        body="# Demo\n\nSee [guide](guide.md) and [web](https://example.com).\n",
    )
    (skill / "guide.md").write_text("guide", encoding="utf-8")
    assert validate_skill(skill).ok


def test_bundled_examples_are_valid():
    for example in sorted(EXAMPLES.iterdir()):
        result = validate_skill(example)
        assert result.ok, f"{example.name}: {result.errors}"


def test_nonportable_name_warns(make_skill):
    result = validate_skill(make_skill("My_Skill"))
    assert result.ok  # warning, not error
    assert any("not portable" in w for w in result.warnings)


def test_todo_and_long_description_warn(make_skill):
    result = validate_skill(make_skill(
        "demo", description="TODO: " + "fill this in later. " * 20))
    assert result.ok
    assert any("TODO" in w for w in result.warnings)
    assert any("matching" in w for w in result.warnings)


def test_clean_skill_has_no_quality_warnings(make_skill):
    assert validate_skill(make_skill("demo")).warnings == []
