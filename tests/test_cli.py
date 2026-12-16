from skillpack.cli import main


def test_cli_init_then_validate(tmp_path, capsys):
    target = tmp_path / "my-skill"
    assert main(["init", str(target)]) == 0
    assert "created skill scaffold" in capsys.readouterr().out
    assert main(["validate", str(target)]) == 0
    assert "PASS" in capsys.readouterr().out


def test_cli_validate_failure_exit_code(tmp_path, capsys):
    folder = tmp_path / "empty"
    folder.mkdir()
    assert main(["validate", str(folder)]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_cli_list(tmp_path, capsys):
    from conftest import write_skill

    skills_dir = tmp_path / "skills"
    write_skill(skills_dir / "alpha")
    write_skill(skills_dir / "beta", name="wrong")
    assert main(["list", str(skills_dir)]) == 0
    out = capsys.readouterr().out
    assert "alpha —" in out
    assert "beta — INVALID" in out


def test_cli_install_and_pack(tmp_path, capsys, make_skill):
    skill = make_skill("demo")
    archive = tmp_path / "demo.skillpack.zip"
    assert main(["pack", str(skill), "-o", str(archive)]) == 0
    assert archive.is_file()

    target = tmp_path / "installed"
    assert main(["install", str(archive), "--target", str(target)]) == 0
    assert (target / "demo" / "SKILL.md").is_file()
    # Second install without --force fails cleanly.
    assert main(["install", str(archive), "--target", str(target)]) == 1
    assert "already exists" in capsys.readouterr().err


def test_cli_validate_strict_promotes_warnings(tmp_path, capsys):
    from conftest import write_skill

    skill = write_skill(tmp_path / "warned")
    text = (skill / "SKILL.md").read_text()
    (skill / "SKILL.md").write_text(
        text.replace("---\n\n", "descripton: typo field\n---\n\n", 1))
    assert main(["validate", str(skill)]) == 0
    assert "WARN" in capsys.readouterr().out
    assert main(["validate", "--strict", str(skill)]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_cli_validate_many_and_json(tmp_path, capsys):
    import json

    from conftest import write_skill

    good = write_skill(tmp_path / "good")
    bad = tmp_path / "bad"
    bad.mkdir()
    assert main(["validate", str(good), str(bad)]) == 1
    assert "1/2 skills valid" in capsys.readouterr().out
    assert main(["validate", "--json", str(good)]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["name"] == "good" and rows[0]["ok"] is True
