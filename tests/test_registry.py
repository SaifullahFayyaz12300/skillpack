"""Tests for the local registry index and `skillpack search`."""

import json

import pytest

from skillpack import SkillpackError, build_index, load_index, search, write_index
from skillpack.cli import main
from skillpack.registry import registry_path

from conftest import write_skill


def write_index_file(path, entries):
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


@pytest.fixture
def index_file(tmp_path):
    return write_index_file(tmp_path / "registry.json", [
        {"name": "credit-saver",
         "description": "Spend fewer generation credits per finished shot.",
         "source": "github:owner/filmmaking-skills/skills/credit-saver",
         "version": "0.1.0", "tags": ["video", "budget"]},
        {"name": "thumbnail-design",
         "description": "One promise per thumbnail, checked at phone size.",
         "source": "github:owner/filmmaking-skills/skills/thumbnail-design",
         "tags": ["video", "youtube"]},
        {"name": "budget-planner",
         "description": "Plan a monthly budget from bank statements.",
         "source": "github:owner/budget-planner"},
    ])


def test_load_index_round_trip(index_file):
    entries = load_index(index_file)
    assert [e.name for e in entries] == [
        "credit-saver", "thumbnail-design", "budget-planner"]
    assert entries[0].install_hint == (
        "skillpack install github:owner/filmmaking-skills/skills/credit-saver")


def test_load_index_accepts_skills_object(tmp_path):
    path = write_index_file(tmp_path / "r.json", {"skills": [
        {"name": "demo", "description": "A demo skill."}]})
    assert load_index(path)[0].name == "demo"


@pytest.mark.parametrize("payload, message", [
    ([{"description": "no name"}], "missing a name"),
    ([{"name": "demo"}], "missing a description"),
    ([{"name": "demo", "description": "x", "tags": "video"}], "non-string tags"),
    ([{"name": "demo", "description": "x"},
      {"name": "demo", "description": "y"}], "duplicate"),
    ({"nope": []}, "must be a JSON list"),
])
def test_load_index_rejects_bad_entries(tmp_path, payload, message):
    path = write_index_file(tmp_path / "r.json", payload)
    with pytest.raises(SkillpackError, match=message):
        load_index(path)


def test_load_index_missing_file(tmp_path):
    with pytest.raises(SkillpackError, match="not found"):
        load_index(tmp_path / "nope.json")


def test_search_ranks_name_over_tags_over_description(index_file):
    results = search("budget", index=index_file)
    assert [e.name for e in results] == ["budget-planner", "credit-saver"]


def test_search_all_tokens_must_match(index_file):
    assert [e.name for e in search("video budget", index=index_file)] == [
        "credit-saver"]
    assert search("video nonexistent", index=index_file) == []


def test_search_exact_name_wins(index_file):
    results = search("credit-saver", index=index_file)
    assert results[0].name == "credit-saver"
    assert results[0].score > 100


def test_search_includes_installed_and_shadows_index(tmp_path, index_file):
    skills = tmp_path / "skills"
    write_skill(skills / "credit-saver",
                description="Spend fewer generation credits per finished shot.")
    results = search("credits", directory=skills, index=index_file)
    assert len(results) == 1
    assert results[0].installed is True
    assert results[0].install_hint is None


def test_search_without_index_or_directory(tmp_path):
    env = {"SKILLPACK_REGISTRY": str(tmp_path / "absent.json")}
    assert search("anything", env=env) == []


def test_search_empty_query_refused():
    with pytest.raises(SkillpackError, match="at least one word"):
        search("  !!!  ")


def test_registry_path_env_override(tmp_path):
    target = tmp_path / "mine.json"
    assert registry_path({"SKILLPACK_REGISTRY": str(target)}) == target


def test_build_and_write_index(tmp_path):
    skills = tmp_path / "skills"
    write_skill(skills / "alpha", description="Alpha skill for testing.")
    write_skill(skills / "beta", description="Beta skill for testing.")
    entries = build_index(skills, source_prefix="github:owner/repo/skills")
    assert [e.source for e in entries] == [
        "github:owner/repo/skills/alpha", "github:owner/repo/skills/beta"]
    out = write_index(entries, tmp_path / "out" / "registry.json")
    assert [e.name for e in load_index(out)] == ["alpha", "beta"]
    assert [e.name for e in search("beta", index=out)] == ["beta"]


def test_build_index_refuses_invalid_skill(tmp_path):
    skills = tmp_path / "skills"
    write_skill(skills / "good", description="A good skill for testing.")
    (skills / "bad").mkdir(parents=True)
    (skills / "bad" / "SKILL.md").write_text("no frontmatter\n", encoding="utf-8")
    with pytest.raises(SkillpackError, match="invalid skill"):
        build_index(skills)


def test_cli_search_and_registry_build(tmp_path, capsys):
    skills = tmp_path / "skills"
    write_skill(skills / "alpha", description="Alpha skill for testing search.")
    index = tmp_path / "registry.json"
    assert main(["registry", "build", str(skills), "-o", str(index),
                 "--source-prefix", "github:owner/repo/skills"]) == 0
    assert "indexed 1 skill(s)" in capsys.readouterr().out

    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["search", "alpha", "--directory", str(empty),
                 "--index", str(index)]) == 0
    out = capsys.readouterr().out
    assert "alpha" in out
    assert "skillpack install github:owner/repo/skills/alpha" in out

    assert main(["search", "alpha", "--directory", str(skills),
                 "--index", str(index), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload[0]["installed"] is True
