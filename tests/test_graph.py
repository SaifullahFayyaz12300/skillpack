"""Tests for skillpack.graph and the `skillpack graph` CLI command."""

import json

import pytest

from skillpack import SkillpackError, generate_completion, skill_graph
from skillpack.cli import main

GOOD = "Do the useful thing well. Use when a task needs it."


def nodes(report):
    return {skill.name: skill for skill in report.skills}


def test_distinctive_name_mention_backtick_and_link(make_skill, tmp_path):
    make_skill("alpha-one", description=GOOD,
               body="# A\n\nCombine with beta-two for the second half.\n")
    make_skill("beta-two", description=GOOD, body="# B\n\nDo it.\n")
    make_skill("gamma-three", description=GOOD,
               body="# G\n\nSee `beta-two` and [beta](../beta-two/).\n")
    report = skill_graph(tmp_path)
    by_name = nodes(report)
    assert by_name["alpha-one"].references == ["beta-two"]
    assert by_name["gamma-three"].references == ["beta-two"]
    assert by_name["beta-two"].referenced_by == ["alpha-one", "gamma-three"]
    assert by_name["beta-two"].incoming == 2
    assert by_name["beta-two"].outgoing == 0
    assert report.ok and report.cycles == []
    edges = {(e.source, e.target): e.files for e in report.edges}
    assert edges[("alpha-one", "beta-two")] == ["alpha-one/SKILL.md"]


def test_longer_tokens_and_file_names_do_not_count(make_skill, tmp_path):
    make_skill("alpha-one", description=GOOD, body=(
        "# A\n\nmy-beta-two, beta-two-extra, beta-two.md and Beta-Two "
        "are not references. Ending a sentence with beta-two. is.\n"))
    make_skill("beta-two", description=GOOD, body="# B\n\nDo it.\n")
    make_skill("gamma-three", description=GOOD, body=(
        "# G\n\nOnly my-beta-two and beta-two.md here.\n"))
    by_name = nodes(skill_graph(tmp_path))
    assert by_name["alpha-one"].references == ["beta-two"]
    assert by_name["gamma-three"].references == []


def test_plain_word_names_need_backticks_or_link(make_skill, tmp_path):
    make_skill("studio", description=GOOD, body="# S\n\nRun the studio.\n")
    make_skill("pacing", description=GOOD, body="# P\n\nKeep pace.\n")
    make_skill("alpha-one", description=GOOD, body=(
        "# A\n\nThe studio decides pacing in plain prose.\n"))
    make_skill("beta-two", description=GOOD, body=(
        "# B\n\nAsk `studio`, then check [pacing](../pacing/).\n"))
    by_name = nodes(skill_graph(tmp_path))
    assert by_name["alpha-one"].references == []
    assert by_name["beta-two"].references == ["pacing", "studio"]
    assert by_name["studio"].referenced_by == ["beta-two"]


def test_supporting_markdown_scanned_other_files_not(make_skill, tmp_path):
    alpha = make_skill("alpha-one", description=GOOD,
                       body="# A\n\nNo mention here.\n")
    (alpha / "examples").mkdir()
    (alpha / "examples" / "notes.md").write_text(
        "Pair with beta-two.\n", encoding="utf-8")
    (alpha / "data.txt").write_text(
        "gamma-three in a text file does not count.\n", encoding="utf-8")
    make_skill("beta-two", description=GOOD, body="# B\n\nDo it.\n")
    make_skill("gamma-three", description=GOOD, body="# G\n\nDo it.\n")
    report = skill_graph(tmp_path)
    assert nodes(report)["alpha-one"].references == ["beta-two"]
    assert report.edges[0].files == ["alpha-one/examples/notes.md"]


def test_self_reference_ignored(make_skill, tmp_path):
    make_skill("alpha-one", description=GOOD, body=(
        "# A\n\nalpha-one refers to `alpha-one` and "
        "[itself](../alpha-one/).\n"))
    report = skill_graph(tmp_path)
    assert report.edges == [] and report.cycles == []
    assert nodes(report)["alpha-one"].orphan


def test_frontmatter_mention_is_not_an_edge(make_skill, tmp_path):
    make_skill("alpha-one",
               description="Works with beta-two. Use when a task needs it.",
               body="# A\n\nNo mention in the body.\n")
    make_skill("beta-two", description=GOOD, body="# B\n\nDo it.\n")
    report = skill_graph(tmp_path)
    assert report.edges == []
    assert [s.name for s in report.orphans] == ["alpha-one", "beta-two"]


def test_orphans_and_hubs_with_tie(make_skill, tmp_path):
    make_skill("alpha-one", description=GOOD,
               body="# A\n\nUse beta-two and gamma-three.\n")
    make_skill("beta-two", description=GOOD, body="# B\n\nDo it.\n")
    make_skill("gamma-three", description=GOOD, body="# G\n\nDo it.\n")
    make_skill("delta-four", description=GOOD,
               body="# D\n\nAlso beta-two and gamma-three.\n")
    make_skill("lonely-five", description=GOOD, body="# L\n\nAlone.\n")
    report = skill_graph(tmp_path)
    assert [s.name for s in report.orphans] == ["lonely-five"]
    assert [s.name for s in report.hubs] == ["beta-two", "gamma-three"]
    assert report.summary["hubs"] == ["beta-two", "gamma-three"]
    assert report.summary["edges"] == 4


def test_cycle_listed_once_and_strict_gates(make_skill, tmp_path, capsys):
    make_skill("alpha-one", description=GOOD, body="# A\n\nSee beta-two.\n")
    make_skill("beta-two", description=GOOD, body="# B\n\nSee gamma-three.\n")
    make_skill("gamma-three", description=GOOD, body="# G\n\nSee alpha-one.\n")
    report = skill_graph(tmp_path)
    assert report.cycles == [["alpha-one", "beta-two", "gamma-three"]]
    # Mutual cross-referencing is normal: ok by default, strict fails.
    assert report.ok and report.healthy()
    assert not report.healthy(strict=True)
    assert main(["graph", str(tmp_path)]) == 0
    assert "cycle: alpha-one -> beta-two -> gamma-three -> alpha-one" \
        in capsys.readouterr().out
    assert main(["graph", str(tmp_path), "--strict"]) == 1
    capsys.readouterr()


def test_diamond_has_no_cycle(make_skill, tmp_path):
    make_skill("alpha-one", description=GOOD,
               body="# A\n\nbeta-two and gamma-three.\n")
    make_skill("beta-two", description=GOOD, body="# B\n\ndelta-four.\n")
    make_skill("gamma-three", description=GOOD, body="# G\n\ndelta-four.\n")
    make_skill("delta-four", description=GOOD, body="# D\n\nDo it.\n")
    report = skill_graph(tmp_path)
    assert report.cycles == [] and report.healthy(strict=True)
    assert [s.name for s in report.hubs] == ["delta-four"]


def test_broken_reference_only_for_sibling_folder_links(make_skill, tmp_path,
                                                         capsys):
    make_skill("alpha-one", description=GOOD, body=(
        "# A\n\nSee [missing](../missing-skill/) and "
        "[also missing](../gone-skill/SKILL.md). A backticked "
        "`live-action-look` style id is not a broken reference, and "
        "neither is [a file](../shared-assets/template.md).\n"))
    make_skill("beta-two", description=GOOD, body="# B\n\nDo it.\n")
    report = skill_graph(tmp_path)
    assert [(b.source, b.target) for b in report.broken_references] == [
        ("alpha-one", "gone-skill"), ("alpha-one", "missing-skill")]
    assert not report.ok and not report.healthy()
    assert main(["graph", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "broken: alpha-one links to missing skill 'missing-skill'" in out


def test_empty_directory_is_empty_graph(tmp_path, capsys):
    report = skill_graph(tmp_path)
    assert report.skills == [] and report.edges == [] and report.ok
    assert report.hubs == [] and report.orphans == []
    assert main(["graph", str(tmp_path)]) == 0
    assert "no skills found" in capsys.readouterr().out


def test_missing_directory_raises(make_skill, tmp_path, capsys):
    with pytest.raises(SkillpackError):
        skill_graph(tmp_path / "nope")
    assert main(["graph", str(tmp_path / "nope")]) == 1
    assert "error:" in capsys.readouterr().err


def test_invalid_skills_included_with_errors(make_skill, tmp_path):
    broken = tmp_path / "broken-one"
    broken.mkdir()
    (broken / "notes.md").write_text(
        "Pair with beta-two.\n", encoding="utf-8")
    bad_frontmatter = tmp_path / "bad-frontmatter"
    bad_frontmatter.mkdir()
    (bad_frontmatter / "SKILL.md").write_text(
        "no frontmatter, but mentions beta-two\n", encoding="utf-8")
    make_skill("beta-two", description=GOOD, body="# B\n\nDo it.\n")
    report = skill_graph(tmp_path)
    by_name = nodes(report)
    assert by_name["broken-one"].valid is False
    assert by_name["broken-one"].errors
    assert by_name["broken-one"].references == ["beta-two"]
    assert by_name["bad-frontmatter"].valid is False
    assert by_name["bad-frontmatter"].references == ["beta-two"]
    assert by_name["beta-two"].incoming == 2
    assert report.summary["invalid"] == 2
    # Invalidity alone does not fail graph; that gate is audit.
    assert report.ok


def test_hidden_dirs_and_plain_files_ignored(make_skill, tmp_path):
    make_skill("alpha-one", description=GOOD, body="# A\n\nDo it.\n")
    hidden = tmp_path / ".cache"
    hidden.mkdir()
    (hidden / "SKILL.md").write_text("# hidden\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("alpha-one\n", encoding="utf-8")
    report = skill_graph(tmp_path)
    assert [s.name for s in report.skills] == ["alpha-one"]


def test_json_shape_and_cli_text(make_skill, tmp_path, capsys):
    make_skill("alpha-one", description=GOOD, body="# A\n\nUse beta-two.\n")
    make_skill("beta-two", description=GOOD, body="# B\n\nDo it.\n")
    make_skill("lonely-five", description=GOOD, body="# L\n\nAlone.\n")
    assert main(["graph", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "alpha-one -> beta-two (referenced by 0)" in out
    assert "hubs: beta-two (1)" in out
    assert "orphans: lonely-five" in out
    assert "graph: 3 skill(s), 1 reference(s)" in out

    assert main(["graph", str(tmp_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True and data["passed"] is True
    assert data["strict"] is False
    assert data["summary"] == {
        "skills": 3, "valid": 3, "invalid": 0, "edges": 1,
        "orphans": 1, "hubs": ["beta-two"], "cycles": 0,
        "broken_references": 0}
    assert data["edges"] == [{"source": "alpha-one", "target": "beta-two",
                              "files": ["alpha-one/SKILL.md"]}]
    assert data["orphans"] == ["lonely-five"]
    assert data["hubs"] == [{"name": "beta-two", "incoming": 1}]
    assert data["cycles"] == [] and data["broken_references"] == []
    alpha = next(s for s in data["skills"] if s["name"] == "alpha-one")
    assert alpha["references"] == ["beta-two"]
    assert alpha["referenced_by"] == [] and alpha["orphan"] is False


def test_cli_defaults_to_configured_directory(make_skill, tmp_path,
                                              monkeypatch, capsys):
    make_skill("alpha-one", description=GOOD, body="# A\n\nDo it.\n")
    monkeypatch.setenv("SKILLPACK_SKILLS_DIR", str(tmp_path))
    assert main(["graph"]) == 0
    assert "alpha-one" in capsys.readouterr().out


def test_completion_includes_graph():
    for shell in ("bash", "zsh", "fish"):
        assert "graph" in generate_completion(shell)
