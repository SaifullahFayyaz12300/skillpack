"""Tests for ``skillpack fmt`` frontmatter formatting (0.35.0).

One skill folder or a whole library: canonical field order, flow
lists, normalised quoting, one blank line after the frontmatter,
LF endings, one trailing newline, body otherwise untouched,
idempotent, --check/--diff for CI, per-skill errors (unparseable,
comments, symlinks) that never stop the rest, --json, completion
from the parser.
"""

import json
import os

import pytest

from skillpack import (FIELD_ORDER, SUPPORTED_SHELLS, SkillpackError,
                       format_skill_text, format_skills,
                       generate_completion, parse_frontmatter)
from skillpack.cli import main


def write(folder, text):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    return folder


MESSY = ("---\n"
         "tags:\n"
         "  - demo\n"
         "  - sample\n"
         "author: 'Ada'\n"
         "description: Use when demoing. Does the thing well.\n"
         "name: alpha\n"
         "version: 1.2.0\n"
         "---\n"
         "# Alpha\n"
         "\n"
         "Do the thing well.")
CANONICAL = ("---\n"
             "name: alpha\n"
             "description: Use when demoing. Does the thing well.\n"
             "version: 1.2.0\n"
             "author: Ada\n"
             "tags: [demo, sample]\n"
             "---\n"
             "\n"
             "# Alpha\n"
             "\n"
             "Do the thing well.\n")


def test_format_skill_text_canonicalises():
    assert format_skill_text(MESSY) == CANONICAL
    assert FIELD_ORDER == ("name", "description", "version",
                           "author", "tags")


def test_format_is_idempotent_and_round_trips():
    once = format_skill_text(MESSY)
    assert format_skill_text(once) == once
    fields, body = parse_frontmatter(once)
    assert fields == {"name": "alpha",
                      "description": "Use when demoing. Does the "
                                     "thing well.",
                      "version": "1.2.0", "author": "Ada",
                      "tags": ["demo", "sample"]}
    assert body.startswith("# Alpha")


def test_unknown_fields_kept_after_known_alphabetically():
    text = ("---\nzeta: last\nname: alpha\n"
            "description: Use when demoing things well.\n"
            "custom-note: keep me\n---\n\n# Alpha\n")
    out = format_skill_text(text)
    keys = [line.split(":")[0] for line in out.splitlines()[1:5]]
    assert keys == ["name", "description", "custom-note", "zeta"]
    assert "custom-note: keep me" in out


def test_quoting_only_when_needed():
    text = ("---\nname: alpha\n"
            "description: 'Note: read this first # carefully'\n"
            "author: \"Ada\"\n"
            "version: '1.2.0'\n"
            "---\n\n# Alpha\n")
    out = format_skill_text(text)
    # ": " and " #" inside force quotes; plain values lose them.
    assert "description: 'Note: read this first # carefully'" in out
    assert "author: Ada" in out
    assert "version: 1.2.0" in out
    assert parse_frontmatter(out)[0]["description"] == \
        "Note: read this first # carefully"


def test_ambiguous_scalars_stay_strings():
    text = ("---\nname: alpha\n"
            "description: Use when demoing things well.\n"
            "author: yes\n"
            "version: 2026-12-23\n"
            "---\n\n# Alpha\n")
    out = format_skill_text(text)
    assert "author: 'yes'" in out
    assert "version: '2026-12-23'" in out
    assert format_skill_text(out) == out


def test_empty_scalar_and_empty_list():
    text = ("---\nname: alpha\n"
            "description: Use when demoing things well.\n"
            "author:\ntags: []\n---\n\n# Alpha\n")
    out = format_skill_text(text)
    assert "author: ''" in out
    assert "tags: []" in out
    fields, _ = parse_frontmatter(out)
    assert fields["author"] == "" and fields["tags"] == []
    assert format_skill_text(out) == out


def test_list_items_with_commas_are_quoted():
    text = ("---\nname: alpha\n"
            "description: Use when demoing things well.\n"
            "tags: ['a, b', plain]\n---\n\n# Alpha\n")
    out = format_skill_text(text)
    assert "tags: ['a, b', plain]" in out
    assert parse_frontmatter(out)[0]["tags"] == ["a, b", "plain"]


def test_body_preserved_apart_from_blank_line_and_final_newline():
    body = "# Alpha  \n\n\nKeep  these   spaces.\n\n\n- one\n- two\n\n\n"
    text = ("---\nname: alpha\n"
            "description: Use when demoing things well.\n"
            "---\n\n\n\n" + body)
    out = format_skill_text(text)
    assert out.endswith("---\n\n# Alpha  \n\n\nKeep  these   "
                        "spaces.\n\n\n- one\n- two\n")


def test_crlf_becomes_lf():
    text = MESSY.replace("\n", "\r\n") + "\r\n"
    assert format_skill_text(text) == CANONICAL


def test_no_body_and_no_trailing_blank_lines():
    text = ("---\ndescription: Use when demoing things well.\n"
            "name: alpha\n---\n\n\n")
    assert format_skill_text(text) == (
        "---\nname: alpha\n"
        "description: Use when demoing things well.\n---\n")


def test_comments_refused_not_dropped():
    text = ("---\n# the demo skill\nname: alpha\n"
            "description: Use when demoing things well.\n"
            "---\n\n# Alpha\n")
    with pytest.raises(SkillpackError, match="comment"):
        format_skill_text(text)


def test_unparseable_frontmatter_is_an_error():
    with pytest.raises(SkillpackError):
        format_skill_text("# No frontmatter at all\n")
    with pytest.raises(SkillpackError):
        format_skill_text("---\nname: alpha\n")


def test_both_quote_kinds_needing_quotes_refused():
    text = ("---\nname: alpha\n"
            "description: 'It''s \"quoted\": yes'\n"
            "---\n\n# Alpha\n")
    # The parser reads the value with both quote kinds and a ": ",
    # which no quoting style can carry back.
    with pytest.raises(SkillpackError, match="both single"):
        format_skill_text(text)


def test_single_skill_write_and_check(tmp_path):
    folder = write(tmp_path / "alpha", MESSY)
    report = format_skills(folder, write=False)
    assert report.kind == "skill" and report.check
    assert report.any_changes
    assert report.summary == {"skills": 1, "unchanged": 0,
                              "changed": 1, "written": 0,
                              "errors": 0}
    skill = report.skills[0]
    assert skill.status == "would-change" and skill.changed
    assert "frontmatter field order" in skill.changes
    assert "-tags:" in skill.diff and "+name: alpha" in skill.diff
    # Check mode wrote nothing.
    assert (folder / "SKILL.md").read_text(encoding="utf-8") == MESSY

    report = format_skills(folder)
    assert report.skills[0].status == "written"
    assert (folder / "SKILL.md").read_text(encoding="utf-8") == CANONICAL
    # Second run: canonical, untouched.
    report = format_skills(folder)
    assert report.skills[0].status == "unchanged"
    assert not report.any_changes


def test_library_mixed_outcomes(tmp_path):
    library = tmp_path / "skills"
    write(library / "alpha", MESSY)
    write(library / "beta", CANONICAL.replace("alpha", "beta")
          .replace("# Alpha", "# Beta"))
    write(library / "broken", "# no frontmatter\n")
    (library / "not-a-skill").mkdir(parents=True)
    (library / ".hidden").mkdir()
    write(library / ".hidden" / "ghost", MESSY)

    report = format_skills(library)
    assert report.kind == "library"
    assert [s.name for s in report.skills] == \
        ["alpha", "beta", "broken"]
    assert report.summary == {"skills": 3, "unchanged": 1,
                              "changed": 1, "written": 1,
                              "errors": 1}
    broken = report.skills[2]
    assert broken.status == "error" and broken.error
    # The good skills were still processed.
    assert (library / "alpha" / "SKILL.md").read_text(
        encoding="utf-8") == CANONICAL
    data = report.to_dict()
    assert data["kind"] == "library" and data["any_changes"]
    assert data["skills"][0]["changes"]


def test_invalid_skill_still_formats(tmp_path):
    # Short description fails validation; fmt is not validate.
    folder = write(tmp_path / "alpha",
                   "---\ndescription: Short.\nname: alpha\n"
                   "---\n# Alpha\n")
    report = format_skills(folder)
    assert report.skills[0].status == "written"
    assert (folder / "SKILL.md").read_text(encoding="utf-8") \
        .startswith("---\nname: alpha\n")


def test_missing_and_empty_paths_are_errors(tmp_path):
    with pytest.raises(SkillpackError):
        format_skills(tmp_path / "nope")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError, match="no SKILL.md"):
        format_skills(empty)
    a_file = tmp_path / "file.txt"
    a_file.write_text("x", encoding="utf-8")
    with pytest.raises(SkillpackError):
        format_skills(a_file)


def test_symlinked_skill_file_not_written(tmp_path):
    folder = tmp_path / "alpha"
    folder.mkdir()
    target = tmp_path / "elsewhere.md"
    target.write_text(MESSY, encoding="utf-8")
    os.symlink(target, folder / "SKILL.md")
    report = format_skills(folder)
    assert report.skills[0].status == "error"
    assert "symlink" in report.skills[0].error
    assert target.read_text(encoding="utf-8") == MESSY
    # Check mode can still read through the link.
    report = format_skills(folder, write=False)
    assert report.skills[0].status == "would-change"


def test_symlinked_library_subfolder_not_written(tmp_path):
    library = tmp_path / "skills"
    library.mkdir()
    real = write(tmp_path / "real-alpha", MESSY)
    os.symlink(real, library / "alpha", target_is_directory=True)
    report = format_skills(library)
    assert report.skills[0].status == "error"
    assert "symlink" in report.skills[0].error
    assert (real / "SKILL.md").read_text(encoding="utf-8") == MESSY


def test_cli_check_diff_write_and_json(tmp_path, capsys):
    folder = write(tmp_path / "alpha", MESSY)
    assert main(["fmt", str(folder), "--check"]) == 1
    out = capsys.readouterr().out
    assert "would reformat" in out and "1 changed" in out
    assert (folder / "SKILL.md").read_text(encoding="utf-8") == MESSY

    assert main(["fmt", str(folder), "--diff"]) == 1
    out = capsys.readouterr().out
    assert "-tags:" in out and "+tags: [demo, sample]" in out

    assert main(["fmt", str(folder), "--check", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["check"] is True and data["any_changes"] is True
    assert data["skills"][0]["status"] == "would-change"
    assert "diff" not in data["skills"][0]

    assert main(["fmt", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "reformatted" in out and "1 written" in out
    assert main(["fmt", str(folder), "--check"]) == 0
    assert "already canonical" in capsys.readouterr().out


def test_cli_error_exit_code(tmp_path, capsys):
    folder = write(tmp_path / "broken", "# no frontmatter\n")
    assert main(["fmt", str(folder)]) == 1
    out = capsys.readouterr().out
    assert "error" in out and "1 error(s)" in out
    assert main(["fmt", str(tmp_path / "nope")]) == 1
    assert "error" in capsys.readouterr().err


def test_completion_includes_fmt():
    for shell in SUPPORTED_SHELLS:
        script = generate_completion(shell)
        assert "fmt" in script
        # bash/zsh spell long options out; fish uses "-l check".
        assert "--check" in script or "-l check" in script
        assert "--diff" in script or "-l diff" in script
