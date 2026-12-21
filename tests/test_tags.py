"""Tests for end-to-end ``tags`` frontmatter support (0.29.0).

Tags are declared in SKILL.md frontmatter as a YAML list — flow style
(``tags: [video, budget]``) or block style (``-`` items) — validated,
carried into registry indexes built from skill folders, matched by
``search``, and surfaced by ``show``/``list``.
"""

import json
import shutil

import pytest

from skillpack import build_index, list_skills, load_index, search, write_index
from skillpack.cli import main
from skillpack.frontmatter import FrontmatterError, parse_frontmatter
from skillpack.show import show_skill
from skillpack.validate import validate_skill

DESC = "A useful demo skill for testing purposes."


def write_tagged(folder, tags_line, name=None):
    folder.mkdir(parents=True, exist_ok=True)
    skill_name = name or folder.name
    (folder / "SKILL.md").write_text(
        f"---\nname: {skill_name}\ndescription: {DESC}\n{tags_line}---\n\n"
        "# Demo\n\nDo the thing.\n",
        encoding="utf-8",
    )
    return folder


# --- frontmatter parser -------------------------------------------------


def test_parse_flow_list():
    fields, _ = parse_frontmatter(
        "---\nname: demo\ntags: [video, budget, 'short form']\n---\nBody\n")
    assert fields["tags"] == ["video", "budget", "short form"]
    assert fields["name"] == "demo"


def test_parse_block_list():
    fields, body = parse_frontmatter(
        "---\nname: demo\ntags:\n  - video\n  - \"budget\"\n"
        "version: 1.0.0\n---\nBody\n")
    assert fields["tags"] == ["video", "budget"]
    assert fields["version"] == "1.0.0"
    assert body == "Body"


def test_parse_empty_flow_list_and_trailing_comma():
    fields, _ = parse_frontmatter("---\ntags: []\n---\nBody\n")
    assert fields["tags"] == []
    fields, _ = parse_frontmatter("---\ntags: [video,]\n---\nBody\n")
    assert fields["tags"] == ["video"]


def test_parse_unclosed_flow_list_raises():
    with pytest.raises(FrontmatterError, match="never closed"):
        parse_frontmatter("---\ntags: [video, budget\n---\nBody\n")


def test_parse_orphan_list_item_raises():
    with pytest.raises(FrontmatterError, match="without a 'key:'"):
        parse_frontmatter("---\nname: demo\n  - video\n---\nBody\n")


def test_quoted_bracket_value_stays_scalar():
    fields, _ = parse_frontmatter(
        '---\ndescription: "[video] captions for short clips"\n---\nBody\n')
    assert fields["description"] == "[video] captions for short clips"


# --- validate ------------------------------------------------------------


def test_validate_accepts_flow_and_block_tags(tmp_path):
    flow = validate_skill(write_tagged(tmp_path / "flow", "tags: [video, budget]\n"))
    assert flow.ok and flow.warnings == []
    assert flow.tags == ["video", "budget"]
    block = validate_skill(write_tagged(
        tmp_path / "block", "tags:\n  - video\n  - budget\n"))
    assert block.ok and block.warnings == []
    assert block.tags == ["video", "budget"]


def test_validate_no_tags_is_fine(make_skill):
    result = validate_skill(make_skill("demo"))
    assert result.ok and result.tags == []


def test_validate_scalar_tags_is_an_error(tmp_path):
    result = validate_skill(write_tagged(tmp_path / "demo", "tags: video\n"))
    assert not result.ok
    assert any("'tags' must be a list" in e for e in result.errors)
    assert result.tags == []


def test_validate_empty_tag_entry_is_an_error(tmp_path):
    result = validate_skill(
        write_tagged(tmp_path / "demo", "tags: [video,, budget]\n"))
    assert not result.ok
    assert any("empty entry" in e for e in result.errors)
    assert result.tags == ["video", "budget"]


def test_validate_empty_tag_list_warns(tmp_path):
    result = validate_skill(write_tagged(tmp_path / "demo", "tags: []\n"))
    assert result.ok
    assert any("list is empty" in w for w in result.warnings)
    assert result.tags == []


def test_validate_duplicate_tags_warn_and_dedupe(tmp_path):
    result = validate_skill(
        write_tagged(tmp_path / "demo", "tags: [video, Video, budget]\n"))
    assert result.ok
    assert any("duplicate tag" in w for w in result.warnings)
    assert result.tags == ["video", "budget"]  # first spelling wins


def test_validate_nonportable_tags_warn(tmp_path):
    result = validate_skill(write_tagged(
        tmp_path / "demo", "tags: [Video, 'short form', under_score, 4k]\n"))
    assert result.ok
    nonportable = [w for w in result.warnings if "not portable" in w]
    assert len(nonportable) == 3  # '4k' is portable, the rest are not
    assert result.tags == ["Video", "short form", "under_score", "4k"]


def test_validate_too_many_tags_warns(tmp_path):
    tags = ", ".join(f"tag-{i}" for i in range(11))
    result = validate_skill(
        write_tagged(tmp_path / "demo", f"tags: [{tags}]\n"))
    assert result.ok
    assert any("11 tags declared" in w for w in result.warnings)


def test_validate_list_where_scalar_belongs_is_an_error(tmp_path):
    folder = tmp_path / "demo"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        f"---\nname: [demo]\ndescription: {DESC}\n---\n\n# Demo\n",
        encoding="utf-8")
    result = validate_skill(folder)
    assert not result.ok
    assert any("'name' must be a single value" in e for e in result.errors)
    assert not any("missing a 'name'" in e for e in result.errors)


def test_validate_tags_is_a_known_field(tmp_path):
    result = validate_skill(write_tagged(tmp_path / "demo", "tags: [video]\n"))
    assert not any("unknown frontmatter field" in w for w in result.warnings)


# --- registry build + search --------------------------------------------


@pytest.fixture
def tagged_library(tmp_path):
    library = tmp_path / "skills"
    write_tagged(library / "credit-saver", "tags: [video, budget]\n")
    write_tagged(library / "plain-skill", "")
    return library


def test_build_index_extracts_tags(tagged_library):
    entries = {e.name: e for e in build_index(tagged_library)}
    assert entries["credit-saver"].tags == ["video", "budget"]
    assert entries["plain-skill"].tags == []


def test_built_index_round_trips_and_searches_by_tag(tagged_library, tmp_path):
    index = write_index(build_index(tagged_library), tmp_path / "registry.json")
    payload = json.loads(index.read_text(encoding="utf-8"))
    by_name = {row["name"]: row for row in payload}
    assert by_name["credit-saver"]["tags"] == ["video", "budget"]
    assert "tags" not in by_name["plain-skill"]  # empty lists stay out
    assert load_index(index)[0].tags == ["video", "budget"]
    # 'budget' appears in no name/description here — only the tag matches.
    assert [e.name for e in search("budget", index=index)] == ["credit-saver"]


def test_search_installed_skill_by_declared_tag(tagged_library, tmp_path):
    empty_index = tmp_path / "registry.json"
    empty_index.write_text("[]", encoding="utf-8")
    results = search("budget", directory=tagged_library, index=empty_index)
    assert [e.name for e in results] == ["credit-saver"]
    assert results[0].installed and results[0].tags == ["video", "budget"]


def test_registry_build_cli_writes_tags(tagged_library, tmp_path, capsys):
    output = tmp_path / "registry.json"
    assert main(["registry", "build", str(tagged_library),
                 "--output", str(output)]) == 0
    assert "indexed 2 skill(s)" in capsys.readouterr().out
    assert load_index(output)[0].tags == ["video", "budget"]


# --- show / list surfacing ----------------------------------------------


def test_show_surfaces_tags(tmp_path, capsys):
    target = tmp_path / "skills"
    write_tagged(target / "demo", "tags: [video, budget]\n")
    detail = show_skill("demo", target)
    assert detail.tags == ["video", "budget"]
    assert detail.to_dict()["tags"] == ["video", "budget"]
    assert detail.fields["tags"] == ["video", "budget"]
    assert main(["show", "demo", "--target", str(target)]) == 0
    assert "  tags: video, budget" in capsys.readouterr().out
    assert main(["show", "demo", "--target", str(target), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["tags"] == ["video", "budget"]


def test_show_without_tags_is_empty_list(make_skill, tmp_path):
    target = tmp_path / "skills"
    target.mkdir()
    shutil.copytree(make_skill("demo"), target / "demo")
    detail = show_skill("demo", target)
    assert detail.tags == [] and detail.to_dict()["tags"] == []


def test_list_surfaces_tags(tagged_library, capsys):
    assert list_skills(tagged_library)[0].tags == ["video", "budget"]
    assert main(["list", str(tagged_library)]) == 0
    out = capsys.readouterr().out
    assert "(tags: video, budget)" in out
    assert main(["list", str(tagged_library), "--json"]) == 0
    rows = {row["name"]: row for row in json.loads(capsys.readouterr().out)}
    assert rows["credit-saver"]["tags"] == ["video", "budget"]
    assert rows["plain-skill"]["tags"] == []


def test_validate_json_surfaces_tags(tmp_path, capsys):
    skill = write_tagged(tmp_path / "demo", "tags: [video]\n")
    assert main(["validate", str(skill), "--json"]) == 0
    row = json.loads(capsys.readouterr().out)[0]
    assert row["tags"] == ["video"] and row["ok"]


# --- tags census command --------------------------------------------------


@pytest.fixture
def census_library(tmp_path):
    library = tmp_path / "skills"
    write_tagged(library / "alpha", "tags: [video, budget]\n")
    write_tagged(library / "beta", "tags: [video, captions]\n")
    write_tagged(library / "gamma", "tags: [video]\n")
    write_tagged(library / "plain", "")
    return library


def test_library_tags_counts_sorted(census_library):
    from skillpack import library_tags

    report = library_tags(census_library)
    # Most-used first; the count-1 tie breaks alphabetically.
    assert [(e.tag, e.count) for e in report.tags] == [
        ("video", 3), ("budget", 1), ("captions", 1)]
    assert report.tags[0].skills == ["alpha", "beta", "gamma"]
    assert report.untagged == ["plain"]
    assert report.summary == {"skills": 4, "tagged": 3, "untagged": 1,
                              "distinct_tags": 3, "invalid": 0}
    payload = report.to_dict()
    assert payload["directory"] == str(census_library)
    assert payload["tags"][0] == {"tag": "video", "count": 3,
                                  "skills": ["alpha", "beta", "gamma"]}
    assert payload["untagged"] == ["plain"]


def test_library_tags_merges_case_variants(tmp_path):
    from skillpack import library_tags

    library = tmp_path / "skills"
    write_tagged(library / "alpha", "tags: [Video, video]\n")
    write_tagged(library / "beta", "tags: [VIDEO]\n")
    report = library_tags(library)
    assert len(report.tags) == 1
    assert report.tags[0].tag == "Video"  # first spelling met wins
    assert report.tags[0].count == 2  # alpha counts once, not twice
    assert report.tags[0].skills == ["alpha", "beta"]


def test_library_tags_counts_invalid_skill_tags(tmp_path):
    from skillpack import library_tags

    library = tmp_path / "skills"
    broken = library / "broken"
    broken.mkdir(parents=True)
    # No description: invalid, but its declared tags still parse.
    (broken / "SKILL.md").write_text(
        "---\nname: broken\ntags: [video]\n---\n\n# Broken\n",
        encoding="utf-8")
    write_tagged(library / "plain", "")
    report = library_tags(library)
    assert [(e.tag, e.skills) for e in report.tags] == [("video", ["broken"])]
    assert report.untagged == ["plain"]
    assert report.summary["invalid"] == 1


def test_tags_cli_human_and_json(census_library, capsys):
    assert main(["tags", str(census_library)]) == 0
    out = capsys.readouterr().out
    assert "video  3 skill(s): alpha, beta, gamma" in out
    assert "budget  1 skill(s): alpha" in out
    assert "untagged  1 skill(s): plain" in out
    assert ("tags: 3 distinct tag(s) across 4 skill(s) "
            "(3 tagged, 1 untagged)") in out
    assert main(["tags", str(census_library), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["distinct_tags"] == 3
    assert [row["tag"] for row in payload["tags"]] == [
        "video", "budget", "captions"]
    assert payload["untagged"] == ["plain"]


def test_tags_cli_no_tags_anywhere(tmp_path, capsys):
    library = tmp_path / "skills"
    write_tagged(library / "alpha", "")
    write_tagged(library / "beta", "tags: []\n")
    assert main(["tags", str(library)]) == 0
    out = capsys.readouterr().out
    assert "untagged  2 skill(s): alpha, beta" in out
    assert "tags: 0 distinct tag(s) across 2 skill(s) (0 tagged, 2 untagged)" in out


def test_tags_cli_empty_and_missing_directory(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["tags", str(empty)]) == 0
    assert f"no skills found in {empty}" in capsys.readouterr().out
    assert main(["tags", str(empty), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["tags"] == [] and payload["untagged"] == []
    assert payload["summary"]["skills"] == 0
    assert main(["tags", str(tmp_path / "nope")]) == 1
    assert "not a directory" in capsys.readouterr().err


def test_tags_cli_uses_configured_directory(census_library, capsys,
                                            monkeypatch):
    monkeypatch.setenv("SKILLPACK_SKILLS_DIR", str(census_library))
    assert main(["tags"]) == 0
    assert "video  3 skill(s)" in capsys.readouterr().out
