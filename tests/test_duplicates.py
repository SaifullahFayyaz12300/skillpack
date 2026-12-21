"""Tests for ``skillpack duplicates`` near-duplicate detection (0.31.0).

Exact normalised-body hash, plus description/body token-set
Jaccard similarity at or above the threshold (default 0.8).
Pairs carry score and reasons, group into connected clusters,
and the CLI exits 1 when any pair is found, else 0.
"""

import json
import math

import pytest

from skillpack import SkillpackError, find_duplicates, generate_completion
from skillpack.cli import main


def write(folder, description, body="# Demo\n\nDo the thing carefully.\n"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\ndescription: {description}\n"
        f"---\n\n{body}",
        encoding="utf-8",
    )
    return folder


BODY = "# Captions\n\nWrite timed captions synced to the voiceover.\n"
# 10 tokens; the variant swaps one, so Jaccard is 9/11 ~= 0.818.
DESC = "captions timing rendering workflow clips frames audio subtitles export vertical"
DESC_NEAR = "captions timing rendering workflow clips frames audio subtitles export horizontal"
# Descriptions/bodies with no shared tokens, to isolate one signal.
ALPHA_DESC = "Alpha budgeting spreadsheets invoices ledger planning."
BETA_DESC = "Beta gardening soil watering seasons harvest."
ALPHA_BODY = "# Alpha\n\nReconcile every invoice against the ledger.\n"
BETA_BODY = "# Beta\n\nWater seedlings before sunrise each morning.\n"


def test_exact_body_duplicate_despite_different_frontmatter(tmp_path, capsys):
    write(tmp_path / "alpha", ALPHA_DESC, body=BODY)
    write(tmp_path / "beta", BETA_DESC, body=BODY)
    report = find_duplicates(tmp_path)
    assert report.skills == 2
    assert len(report.pairs) == 1
    pair = report.pairs[0]
    assert pair.skills == ["alpha", "beta"]
    assert pair.similarity == 1.0
    assert pair.reasons == ["exact-body"]
    assert pair.body_similarity == 1.0
    assert report.groups == [["alpha", "beta"]]
    assert main(["duplicates", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "alpha <-> beta  similarity 1.00 — exact-body" in out
    assert "duplicates: 1 pair(s) in 1 group(s) (1 exact-body)" in out


def test_exact_body_ignores_cosmetic_whitespace(tmp_path):
    write(tmp_path / "alpha", ALPHA_DESC, body=BODY)
    write(tmp_path / "beta", BETA_DESC,
          body="\n\n# Captions   \n\nWrite timed captions synced "
               "to the voiceover.  \n\n\n")
    report = find_duplicates(tmp_path)
    assert [pair.reasons for pair in report.pairs] == [["exact-body"]]


def test_similar_description_above_threshold(tmp_path):
    write(tmp_path / "alpha", DESC, body=ALPHA_BODY)
    write(tmp_path / "beta", DESC_NEAR, body=BETA_BODY)
    report = find_duplicates(tmp_path)
    assert len(report.pairs) == 1
    pair = report.pairs[0]
    assert pair.reasons == ["similar-description"]
    assert pair.description_similarity == pytest.approx(9 / 11)
    assert pair.similarity == pytest.approx(9 / 11)
    assert pair.body_similarity == 0.0


def test_similar_body_above_threshold(tmp_path):
    body = "alpha bravo charlie delta echo foxtrot golf hotel india juliet"
    near = "alpha bravo charlie delta echo foxtrot golf hotel india kilo"
    write(tmp_path / "alpha", ALPHA_DESC, body=body + "\n")
    write(tmp_path / "beta", BETA_DESC, body=near + "\n")
    report = find_duplicates(tmp_path)
    assert len(report.pairs) == 1
    pair = report.pairs[0]
    assert pair.reasons == ["similar-body"]
    assert pair.body_similarity == pytest.approx(9 / 11)


def test_both_similarity_reasons_are_reported(tmp_path):
    body = "alpha bravo charlie delta echo foxtrot golf hotel india juliet"
    near = "alpha bravo charlie delta echo foxtrot golf hotel india kilo"
    write(tmp_path / "alpha", DESC, body=body + "\n")
    write(tmp_path / "beta", DESC_NEAR, body=near + "\n")
    pair = find_duplicates(tmp_path).pairs[0]
    assert pair.reasons == ["similar-description", "similar-body"]


def test_exact_body_supersedes_similar_body(tmp_path):
    write(tmp_path / "alpha", DESC, body=BODY)
    write(tmp_path / "beta", DESC_NEAR, body=BODY)
    pair = find_duplicates(tmp_path).pairs[0]
    assert pair.reasons == ["exact-body", "similar-description"]


def test_below_threshold_is_clean_and_exits_zero(tmp_path, capsys):
    # 5 shared of 15 distinct description tokens: Jaccard 1/3.
    write(tmp_path / "alpha",
          "captions timing rendering workflow clips alpha bravo charlie delta echo",
          body=ALPHA_BODY)
    write(tmp_path / "beta",
          "captions timing rendering workflow clips foxtrot golf hotel india juliet",
          body=BETA_BODY)
    report = find_duplicates(tmp_path)
    assert report.pairs == [] and report.groups == []
    assert not report.any_duplicates
    assert main(["duplicates", str(tmp_path)]) == 0
    assert "no duplicate skills found" in capsys.readouterr().out


def test_custom_threshold_moves_the_line(tmp_path):
    write(tmp_path / "alpha", DESC, body=ALPHA_BODY)
    write(tmp_path / "beta", DESC_NEAR, body=BETA_BODY)
    assert find_duplicates(tmp_path, threshold=0.9).pairs == []
    assert len(find_duplicates(tmp_path, threshold=0.8).pairs) == 1
    assert len(find_duplicates(tmp_path, threshold=1.0).pairs) == 0


@pytest.mark.parametrize("threshold",
                         [0, -0.5, 1.01, math.nan, math.inf])
def test_invalid_threshold_raises(tmp_path, threshold):
    write(tmp_path / "alpha", ALPHA_DESC)
    with pytest.raises(SkillpackError, match="threshold must be"):
        find_duplicates(tmp_path, threshold=threshold)


def test_invalid_threshold_cli_exits_nonzero(tmp_path, capsys):
    write(tmp_path / "alpha", ALPHA_DESC)
    for value in ("0", "1.5"):
        assert main(["duplicates", str(tmp_path),
                     "--threshold", value]) == 1
        assert "threshold must be" in capsys.readouterr().err


def test_empty_directory_and_single_skill_are_clean(tmp_path, capsys):
    report = find_duplicates(tmp_path)
    assert report.skills == 0 and report.pairs == []
    assert main(["duplicates", str(tmp_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"] == {"skills": 0, "pairs": 0, "groups": 0,
                                "exact_body": 0}
    assert data["pairs"] == [] and data["groups"] == []

    write(tmp_path / "alpha", ALPHA_DESC, body=BODY)
    assert find_duplicates(tmp_path).pairs == []
    assert main(["duplicates", str(tmp_path)]) == 0
    capsys.readouterr()


def test_json_shape_and_exit_code(tmp_path, capsys):
    write(tmp_path / "alpha", DESC, body=ALPHA_BODY)
    write(tmp_path / "beta", DESC_NEAR, body=BETA_BODY)
    assert main(["duplicates", str(tmp_path), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["directory"] == str(tmp_path)
    assert data["threshold"] == 0.8
    assert data["summary"] == {"skills": 2, "pairs": 1, "groups": 1,
                                "exact_body": 0}
    assert data["groups"] == [["alpha", "beta"]]
    assert data["pairs"] == [{
        "skills": ["alpha", "beta"],
        "similarity": round(9 / 11, 4),
        "reasons": ["similar-description"],
        "description_similarity": round(9 / 11, 4),
        "body_similarity": 0.0,
    }]


def test_three_copies_form_one_group(tmp_path, capsys):
    for name in ("alpha", "beta", "gamma"):
        write(tmp_path / name, f"{name} unique words here.", body=BODY)
    report = find_duplicates(tmp_path)
    assert len(report.pairs) == 3
    assert report.groups == [["alpha", "beta", "gamma"]]
    assert report.summary["exact_body"] == 3
    assert main(["duplicates", str(tmp_path)]) == 1
    assert "group: alpha, beta, gamma" in capsys.readouterr().out


def test_empty_bodies_never_match(tmp_path):
    write(tmp_path / "alpha", ALPHA_DESC, body="")
    write(tmp_path / "beta", BETA_DESC, body="\n\n")
    assert find_duplicates(tmp_path).pairs == []


def test_folders_without_skill_md_and_hidden_are_skipped(tmp_path):
    write(tmp_path / "alpha", ALPHA_DESC, body=BODY)
    (tmp_path / "not-a-skill").mkdir()
    write(tmp_path / ".hidden", BETA_DESC, body=BODY)
    report = find_duplicates(tmp_path)
    assert report.skills == 1 and report.pairs == []


def test_missing_directory_is_an_error(tmp_path, capsys):
    with pytest.raises(SkillpackError, match="not a directory"):
        find_duplicates(tmp_path / "missing")
    assert main(["duplicates", str(tmp_path / "missing")]) == 1
    assert "not a directory" in capsys.readouterr().err


def test_pairs_sort_by_similarity_then_name(tmp_path):
    write(tmp_path / "alpha", DESC, body=BODY)
    write(tmp_path / "beta", BETA_DESC, body=BODY)
    write(tmp_path / "gamma", DESC_NEAR, body=BETA_BODY)
    report = find_duplicates(tmp_path)
    assert [(pair.skills, pair.reasons) for pair in report.pairs] == [
        (["alpha", "beta"], ["exact-body"]),
        (["alpha", "gamma"], ["similar-description"]),
    ]


def test_completion_covers_duplicates():
    for shell in ("bash", "zsh", "fish"):
        script = generate_completion(shell)
        assert "duplicates" in script
        assert "threshold" in script
