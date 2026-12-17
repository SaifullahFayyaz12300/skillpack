"""Tests for skillpack.audit and the `skillpack audit` CLI command."""

import json

import pytest

from skillpack import SkillpackError, audit
from skillpack.cli import main

GOOD = "Do the useful thing well. Use when a task needs it."
BODY = "# Demo\n\nDo the thing.\n\n## Steps\n\n1. One.\n"


def test_clean_library_grades_a(make_skill, tmp_path):
    make_skill("alpha", description=GOOD, body=BODY)
    make_skill("beta", description="Do the other thing well. "
               "Use when another task needs it.", body=BODY)
    report = audit(tmp_path)
    assert report.ok and report.healthy(strict=True)
    assert report.grade == "A"
    assert [s.name for s in report.skills] == ["alpha", "beta"]
    summary = report.to_dict()["summary"]
    assert summary == {"skills": 2, "valid": 2, "lint_clean": 2,
                       "errors": 0, "warnings": 0}


def test_warning_only_library_grades_b_and_strict_fails(make_skill, tmp_path):
    make_skill("alpha", description="A useful demo skill for testing.",
               body=BODY)
    report = audit(tmp_path)
    assert report.ok and report.grade == "B"
    assert report.warnings >= 1
    assert not report.healthy(strict=True)


def test_broken_skill_grades_c_or_d(make_skill, tmp_path):
    make_skill("alpha", description=GOOD, body=BODY)
    bad = make_skill("beta", description=GOOD,
                     body="# Demo\n\nSee [missing](nope.md).\n")
    assert bad.is_dir()
    report = audit(tmp_path)
    assert not report.ok and report.grade == "C"
    assert report.errors >= 1


def test_empty_directory_fails_doctor(tmp_path):
    report = audit(tmp_path)
    assert not report.ok and report.skills == []
    assert report.errors == 1  # doctor: no skill folders found


def test_missing_directory_raises(tmp_path):
    with pytest.raises(SkillpackError):
        audit(tmp_path / "nope")


def test_cli_audit_exit_codes_and_json(make_skill, tmp_path, capsys):
    make_skill("alpha", description=GOOD, body=BODY)
    assert main(["audit", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "grade A" in out
    assert main(["audit", str(tmp_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["grade"] == "A" and data["passed"] is True
    make_skill("beta", description="No trigger here at all, just words.",
               body=BODY)
    assert main(["audit", str(tmp_path), "--strict"]) == 1
