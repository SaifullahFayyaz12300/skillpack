"""Config file: default skills directory resolution and the config command."""

import json

import pytest

from skillpack.cli import main
from skillpack.config import config_path, default_skills_dir, load_config, set_skills_dir
from skillpack.core import DEFAULT_SKILLS_DIR, SkillpackError


def env_for(tmp_path, **extra):
    env = {"SKILLPACK_CONFIG": str(tmp_path / "config.toml")}
    env.update(extra)
    return env


def test_default_when_no_config(tmp_path):
    config = load_config(env_for(tmp_path))
    assert config.skills_dir == DEFAULT_SKILLS_DIR
    assert config.skills_dir_source == "default"
    assert config.config_exists is False


def test_config_file_skills_dir(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text('# mine\nskills_dir = "/tmp/my-skills"\n', encoding="utf-8")
    config = load_config(env_for(tmp_path))
    assert str(config.skills_dir) == "/tmp/my-skills"
    assert config.skills_dir_source == "config"
    assert config.config_exists is True


def test_env_overrides_config_file(tmp_path):
    (tmp_path / "config.toml").write_text(
        'skills_dir = "/tmp/from-file"\n', encoding="utf-8")
    config = load_config(env_for(tmp_path, SKILLPACK_SKILLS_DIR="/tmp/from-env"))
    assert str(config.skills_dir) == "/tmp/from-env"
    assert config.skills_dir_source == "env"


def test_tilde_and_variable_expansion(tmp_path):
    (tmp_path / "config.toml").write_text(
        'skills_dir = "$HOME/skills-here"\n', encoding="utf-8")
    config = load_config(env_for(tmp_path, HOME="/home/tester"))
    assert str(config.skills_dir) == "/home/tester/skills-here"


def test_unknown_keys_ignored_and_single_quotes(tmp_path):
    (tmp_path / "config.toml").write_text(
        "[future]\nother = 1\nskills_dir = '/tmp/single'\n", encoding="utf-8")
    assert str(default_skills_dir(env_for(tmp_path))) == "/tmp/single"


def test_malformed_skills_dir_is_an_error(tmp_path):
    (tmp_path / "config.toml").write_text("skills_dir = /tmp/no-quotes\n",
                                         encoding="utf-8")
    with pytest.raises(SkillpackError, match="quoted string"):
        load_config(env_for(tmp_path))


def test_empty_skills_dir_is_an_error(tmp_path):
    (tmp_path / "config.toml").write_text('skills_dir = "  "\n', encoding="utf-8")
    with pytest.raises(SkillpackError, match="empty"):
        load_config(env_for(tmp_path))


def test_config_path_xdg(tmp_path):
    path = config_path({"XDG_CONFIG_HOME": str(tmp_path / "xdg")})
    assert path == tmp_path / "xdg" / "skillpack" / "config.toml"


def test_set_skills_dir_creates_and_preserves(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text("# keep me\nother = 1\nskills_dir = \"/old\"\nskills_dir = \"/dup\"\n",
                   encoding="utf-8")
    config = set_skills_dir("/tmp/new-skills", env_for(tmp_path))
    text = cfg.read_text(encoding="utf-8")
    assert "# keep me" in text and "other = 1" in text
    assert text.count("skills_dir") == 1
    assert str(config.skills_dir) == "/tmp/new-skills"
    assert config.skills_dir_source == "config"


def test_set_skills_dir_creates_parent_dirs(tmp_path):
    env = {"SKILLPACK_CONFIG": str(tmp_path / "deep" / "config.toml")}
    set_skills_dir("~/skills", env)
    assert (tmp_path / "deep" / "config.toml").is_file()


def test_cli_config_show_set_and_json(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SKILLPACK_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.delenv("SKILLPACK_SKILLS_DIR", raising=False)
    target = tmp_path / "my-skills"
    assert main(["config", "--set-skills-dir", str(target)]) == 0
    out = capsys.readouterr().out
    assert str(target) in out and "from config" in out
    assert main(["config", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["skills_dir"] == str(target)
    assert data["config_exists"] is True


def test_cli_install_uses_configured_directory(tmp_path, monkeypatch, make_skill):
    monkeypatch.setenv("SKILLPACK_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.delenv("SKILLPACK_SKILLS_DIR", raising=False)
    target = tmp_path / "configured"
    assert main(["config", "--set-skills-dir", str(target)]) == 0
    skill = make_skill("demo")
    assert main(["install", str(skill)]) == 0
    assert (target / "demo" / "SKILL.md").is_file()
    # list and doctor also default to the configured directory
    assert main(["list"]) == 0
    assert main(["doctor"]) == 0
