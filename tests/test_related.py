"""Tests for ``skillpack related`` recommendations (0.30.0).

Scoring: shared declared tags 10 each (case-insensitive), direct
references either way 8 per direction (``graph``'s definition),
shared meaningful description keywords 1 each capped at 5 with
stopwords removed. Ranked by score, ties by name, self excluded,
zero scores dropped.
"""

import json

import pytest

from skillpack import SkillpackError, related_skills
from skillpack.cli import main


def write(folder, description, tags=None, body="# Demo\n\nDo the thing.\n"):
    folder.mkdir(parents=True, exist_ok=True)
    tags_line = f"tags: [{', '.join(tags)}]\n" if tags else ""
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\ndescription: {description}\n"
        f"{tags_line}---\n\n{body}",
        encoding="utf-8",
    )
    return folder


# Descriptions with no shared meaningful words, so tag/reference
# scores are tested in isolation.
ALPHA = "Alpha captions timing rendering workflow guide."
BETA = "Beta budgeting spreadsheets invoices ledger planning."
GAMMA = "Gamma photography lighting portraits studio sessions."
DELTA = "Delta gardening soil watering seasons harvest."


def test_shared_tags_rank_and_are_case_insensitive(tmp_path):
    write(tmp_path / "alpha", ALPHA, tags=["video", "budget"])
    write(tmp_path / "beta", BETA, tags=["video", "budget"])
    write(tmp_path / "gamma", GAMMA, tags=["Video"])
    write(tmp_path / "delta", DELTA, tags=["garden"])
    report = related_skills(tmp_path, "alpha")
    assert [(r.name, r.score) for r in report.related] == [
        ("beta", 20), ("gamma", 10)]
    assert report.related[0].shared_tags == ["budget", "video"]
    assert "shared tag(s): budget, video (+20)" in report.related[0].reasons


def test_references_score_both_directions(tmp_path):
    write(tmp_path / "alpha-core", ALPHA,
          body="# A\n\nCombine with beta-tools and gamma-tools.\n")
    write(tmp_path / "beta-tools", BETA,
          body="# B\n\nPair with alpha-core for the full flow.\n")
    write(tmp_path / "gamma-tools", GAMMA)
    report = related_skills(tmp_path, "alpha-core")
    assert [(r.name, r.score) for r in report.related] == [
        ("beta-tools", 16), ("gamma-tools", 8)]
    assert report.related[0].references == ["outgoing", "incoming"]
    assert report.related[1].references == ["outgoing"]


def test_incoming_only_reference(tmp_path):
    write(tmp_path / "alpha-core", ALPHA)
    write(tmp_path / "beta-tools", BETA,
          body="# B\n\nAlways run alpha-core first.\n")
    report = related_skills(tmp_path, "alpha-core")
    assert [(r.name, r.score, r.references) for r in report.related] == [
        ("beta-tools", 8, ["incoming"])]


def test_shared_description_keywords_ignore_stopwords(tmp_path):
    write(tmp_path / "alpha",
          "Use this skill when captions timing matters for clips.")
    write(tmp_path / "beta",
          "Use this skill when captions timing needs checking.")
    write(tmp_path / "gamma",
          "Use this skill when captions are translated abroad.")
    report = related_skills(tmp_path, "alpha")
    assert [(r.name, r.score) for r in report.related] == [
        ("beta", 2), ("gamma", 1)]
    assert report.related[0].shared_words == ["captions", "timing"]


def test_keyword_score_is_capped_below_a_shared_tag(tmp_path):
    words = "captions timing rendering workflow guide clips frames audio"
    write(tmp_path / "alpha", f"Alpha {words} overview.")
    write(tmp_path / "beta", f"Beta {words} summary.")
    report = related_skills(tmp_path, "alpha")
    assert report.related[0].score == 5
    assert len(report.related[0].shared_words) == 8


def test_self_is_never_recommended(tmp_path):
    write(tmp_path / "alpha", ALPHA, tags=["video"],
          body="# A\n\nSee alpha for details.\n")
    write(tmp_path / "beta", BETA, tags=["video"])
    report = related_skills(tmp_path, "alpha")
    assert [r.name for r in report.related] == ["beta"]


def test_limit_caps_results(tmp_path):
    write(tmp_path / "alpha", ALPHA, tags=["video", "budget"])
    write(tmp_path / "beta", BETA, tags=["video", "budget"])
    write(tmp_path / "gamma", GAMMA, tags=["video"])
    report = related_skills(tmp_path, "alpha", limit=1)
    assert [r.name for r in report.related] == ["beta"]
    assert report.limit == 1


def test_no_match_is_empty_not_an_error(tmp_path, capsys):
    write(tmp_path / "alpha", ALPHA, tags=["video"])
    write(tmp_path / "delta", DELTA, tags=["garden"])
    assert related_skills(tmp_path, "alpha").related == []
    assert main(["related", "alpha", "--target", str(tmp_path)]) == 0
    assert "no related skills for alpha" in capsys.readouterr().out


def test_unknown_name_raises_and_cli_exits_1(tmp_path, capsys):
    write(tmp_path / "alpha", ALPHA)
    with pytest.raises(SkillpackError, match="no installed skill 'nope'"):
        related_skills(tmp_path, "nope")
    assert main(["related", "nope", "--target", str(tmp_path)]) == 1
    assert "no installed skill 'nope'" in capsys.readouterr().err


def test_path_like_name_and_missing_directory(tmp_path, capsys):
    write(tmp_path / "alpha", ALPHA)
    with pytest.raises(SkillpackError, match="not a path"):
        related_skills(tmp_path, "../alpha")
    assert main(["related", "a/b", "--target", str(tmp_path)]) == 1
    assert main(["related", "alpha", "--target",
                 str(tmp_path / "missing")]) == 1
    assert "not a directory" in capsys.readouterr().err


def test_limit_below_one_is_an_error(tmp_path):
    write(tmp_path / "alpha", ALPHA)
    with pytest.raises(SkillpackError, match="limit must be at least 1"):
        related_skills(tmp_path, "alpha", limit=0)


def test_cli_human_and_json_output(tmp_path, capsys):
    write(tmp_path / "alpha", ALPHA, tags=["video"])
    write(tmp_path / "beta", BETA, tags=["video"])
    assert main(["related", "alpha", "--target", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "related to alpha:" in out
    assert "beta  score 10" in out and "shared tag(s): video" in out

    assert main(["related", "alpha", "--target", str(tmp_path),
                 "--limit", "5", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["name"] == "alpha" and data["limit"] == 5
    assert data["directory"] == str(tmp_path)
    assert data["related"] == [{
        "name": "beta", "score": 10, "shared_tags": ["video"],
        "references": [], "shared_words": [],
        "reasons": ["shared tag(s): video (+10)"],
    }]
