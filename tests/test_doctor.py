import json

from conftest import write_skill

from skillpack.cli import main
from skillpack.doctor import doctor
from skillpack.validate import validate_skill


def test_doctor_healthy_directory(tmp_path):
    skills = tmp_path / "skills"
    write_skill(skills / "alpha")
    write_skill(skills / "beta",
                description="Another distinct skill used for doctor tests.")
    report = doctor(skills)
    assert report.ok
    assert report.healthy(strict=True)
    assert len(report.skills) == 2
    assert report.to_dict()["summary"] == {
        "skills": 2, "valid": 2, "errors": 0, "warnings": 0}


def test_doctor_missing_directory_is_an_error_not_a_crash(tmp_path):
    report = doctor(tmp_path / "nope")
    assert not report.ok
    assert "does not exist" in report.errors[0].message


def test_doctor_empty_directory(tmp_path):
    report = doctor(tmp_path)
    assert not report.ok
    assert "no skill folders" in report.errors[0].message


def test_doctor_reports_invalid_skill_and_stray_file(tmp_path):
    skills = tmp_path / "skills"
    write_skill(skills / "alpha")
    write_skill(skills / "beta", name="wrong")
    (skills / "notes.txt").write_text("stray", encoding="utf-8")
    report = doctor(skills)
    assert not report.ok
    assert any(i.where == "beta" and i.severity == "error"
               for i in report.issues)
    assert any(i.where == "notes.txt" and i.severity == "warning"
               for i in report.issues)


def test_doctor_warns_on_duplicate_descriptions_and_todos(tmp_path):
    skills = tmp_path / "skills"
    write_skill(skills / "alpha", body="# Alpha\n\nTODO: finish this.\n")
    write_skill(skills / "beta")  # same default description as alpha
    report = doctor(skills)
    assert report.ok  # warnings only
    assert not report.healthy(strict=True)
    messages = " ".join(i.message for i in report.warnings)
    assert "identical" in messages
    assert "TODO" in messages


def test_doctor_broken_symlink(tmp_path):
    skills = tmp_path / "skills"
    write_skill(skills / "alpha")
    (skills / "ghost").symlink_to(tmp_path / "gone")
    report = doctor(skills)
    assert any(i.where == "ghost" and "broken symlink" in i.message
               for i in report.errors)


def test_cli_doctor_exit_codes_and_json(tmp_path, capsys):
    skills = tmp_path / "skills"
    write_skill(skills / "alpha")
    assert main(["doctor", str(skills)]) == 0
    assert "1/1 skills valid" in capsys.readouterr().out

    assert main(["doctor", str(skills), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["skills"][0]["name"] == "alpha"

    write_skill(skills / "beta", name="wrong")
    assert main(["doctor", str(skills)]) == 1
    capsys.readouterr()


def test_optional_version_and_author_fields(tmp_path):
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "---\nname: demo\n"
        "description: A useful demo skill for testing purposes.\n"
        "version: 1.2.0\nauthor: Ada\n---\n\n# Demo\n\nDo it.\n",
        encoding="utf-8")
    result = validate_skill(folder)
    assert result.ok
    assert result.version == "1.2.0"
    assert result.author == "Ada"
    assert result.warnings == []


def test_unknown_field_and_bad_version_warn_but_pass(tmp_path):
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "---\nname: demo\n"
        "description: A useful demo skill for testing purposes.\n"
        "version: v2\ndescripton: typo field\n---\n\n# Demo\n\nDo it.\n",
        encoding="utf-8")
    result = validate_skill(folder)
    assert result.ok
    joined = " ".join(result.warnings)
    assert "unknown frontmatter field 'descripton'" in joined
    assert "not MAJOR.MINOR.PATCH" in joined
