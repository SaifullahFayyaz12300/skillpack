"""Tests for skillpack.lint and the `skillpack lint` CLI command."""

import json

from skillpack import lint_skill, lint_skills
from skillpack.cli import main

GOOD_DESCRIPTION = "Do the useful thing well. Use when a task needs it."


def messages(result):
    return [issue.message for issue in result.issues]


def test_clean_skill_lints_clean(make_skill):
    folder = make_skill(description=GOOD_DESCRIPTION,
                        body="# Demo\n\nDo the thing.\n\n## Steps\n\n1. One.\n")
    result = lint_skill(folder)
    assert result.ok and result.issues == []
    assert result.healthy(strict=True)


def test_description_without_when_trigger_warns(make_skill):
    folder = make_skill(
        description="A useful demo skill for testing purposes here.")
    result = lint_skill(folder)
    assert result.ok  # warning only
    assert any("when to use" in m for m in messages(result))
    assert not result.healthy(strict=True)


def test_broken_link_in_supporting_file_is_error(make_skill):
    folder = make_skill(description=GOOD_DESCRIPTION,
                        body="# Demo\n\nSee [template](template.md).\n")
    (folder / "template.md").write_text(
        "# Template\n\nSee [missing](nope.md) and [web](https://x.test).\n",
        encoding="utf-8")
    result = lint_skill(folder)
    assert not result.ok
    broken = [i for i in result.errors if "broken relative link" in i.message]
    assert len(broken) == 1
    assert broken[0].where == "template.md" and broken[0].line == 3


def test_links_in_code_are_examples_not_errors(make_skill):
    folder = make_skill(description=GOOD_DESCRIPTION,
                        body="# Demo\n\nSee [template](template.md).\n")
    (folder / "template.md").write_text(
        "# Template\n\n```\n[example](missing.md)\n```\n\n"
        "Inline `[also](missing.md)` example.\n",
        encoding="utf-8")
    assert lint_skill(folder).ok


def test_placeholder_text_warns_with_line(make_skill):
    folder = make_skill(description=GOOD_DESCRIPTION,
                        body="# Demo\n\nTODO: write this properly.\n")
    result = lint_skill(folder)
    hits = [i for i in result.warnings if "placeholder" in i.message]
    assert len(hits) == 1 and hits[0].line == 8  # frontmatter counts


def test_heading_skip_duplicate_and_empty_section(make_skill):
    body = ("# Demo\n\nIntro.\n\n### Deep first\n\nText.\n\n"
            "## Steps\n\n## Steps\n\nMore.\n\n## Empty\n")
    folder = make_skill(description=GOOD_DESCRIPTION, body=body)
    found = messages(lint_skill(folder))
    assert any("heading level jumps" in m for m in found)
    assert any("duplicate heading" in m for m in found)
    assert any("empty section 'Empty'" in m for m in found)


def test_parent_section_with_subsections_is_not_empty(make_skill):
    body = "# Demo\n\n## Guide\n\n### Part one\n\nContent.\n"
    folder = make_skill(description=GOOD_DESCRIPTION, body=body)
    assert not any("empty section" in m
                   for m in messages(lint_skill(folder)))


def test_missing_and_multiple_h1(make_skill):
    no_h1 = make_skill("no-h1", description=GOOD_DESCRIPTION,
                       body="## Only a section\n\nText.\n")
    assert any("no top-level" in m for m in messages(lint_skill(no_h1)))
    two_h1 = make_skill("two-h1", description=GOOD_DESCRIPTION,
                        body="# One\n\nText.\n\n# Two\n\nMore.\n")
    assert any("2 top-level" in m for m in messages(lint_skill(two_h1)))


def test_orphan_supporting_file_warns(make_skill):
    folder = make_skill(description=GOOD_DESCRIPTION)
    (folder / "orphan-template.md").write_text("# Orphan\n\nFill me.\n",
                                               encoding="utf-8")
    result = lint_skill(folder)
    assert any("not referenced" in m for m in messages(result))
    # Referencing it from SKILL.md clears the warning.
    skill_md = folder / "SKILL.md"
    skill_md.write_text(skill_md.read_text(encoding="utf-8")
                        + "\nUse [orphan-template.md](orphan-template.md).\n",
                        encoding="utf-8")
    assert not any("not referenced" in m
                   for m in messages(lint_skill(folder)))


def test_validation_errors_are_included(make_skill):
    folder = make_skill(name="other-name", description=GOOD_DESCRIPTION)
    result = lint_skill(folder)
    assert not result.ok
    assert any("does not match folder name" in m for m in messages(result))


def test_missing_folder_reports_error(tmp_path):
    result = lint_skill(tmp_path / "nope")
    assert not result.ok and result.errors


def test_lint_skills_multiple(make_skill):
    a = make_skill("aaa", description=GOOD_DESCRIPTION)
    b = make_skill("bbb", description=GOOD_DESCRIPTION,
                   body="# Bbb\n\nTODO later.\n")
    results = lint_skills([a, b])
    assert [r.name for r in results] == ["aaa", "bbb"]
    assert results[0].issues == [] and results[1].warnings


def test_cli_lint_exit_codes_and_json(make_skill, capsys):
    good = make_skill("good", description=GOOD_DESCRIPTION)
    warny = make_skill("warny", description=GOOD_DESCRIPTION,
                       body="# Warny\n\nTODO later.\n")
    assert main(["lint", str(good)]) == 0
    assert "PASS" in capsys.readouterr().out
    assert main(["lint", str(warny)]) == 0  # warnings pass by default
    capsys.readouterr()
    assert main(["lint", "--strict", str(warny)]) == 1
    capsys.readouterr()
    assert main(["lint", "--json", str(good), str(warny)]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["name"] for r in rows] == ["good", "warny"]
    assert rows[1]["warnings"] == 1 and rows[1]["passed"] is True
