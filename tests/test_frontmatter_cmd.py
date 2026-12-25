import json
import os
import stat

import pytest

from skillpack.cli import main
from skillpack.core import SkillpackError
from skillpack.frontmatter_cmd import (edit_frontmatter,
                                       parse_frontmatter_value,
                                       read_frontmatter,
                                       render_frontmatter)

VALID = ("---\n"
         "name: demo\n"
         "description: A useful demo skill for testing purposes.\n"
         "---\n"
         "\n"
         "# Demo\n"
         "\n"
         "Do the thing.\n")


def write_raw(tmp_path, text, folder="demo"):
    skill = tmp_path / folder
    skill.mkdir(parents=True, exist_ok=True)
    (skill / "SKILL.md").write_bytes(text.encode("utf-8"))
    return skill


def test_view_folder_and_file(tmp_path):
    skill = write_raw(tmp_path, VALID.replace(
        "---\n\n# Demo", "tags: [video, captions]\nversion: 0.1.0\n"
        "---\n\n# Demo"))
    report = read_frontmatter(skill)
    assert report.fields == {
        "name": "demo",
        "description": "A useful demo skill for testing purposes.",
        "tags": ["video", "captions"],
        "version": "0.1.0",
    }
    assert report.changed is False
    assert report.errors == [] and report.warnings == []
    assert read_frontmatter(skill / "SKILL.md").fields == report.fields
    rendered = render_frontmatter(report)
    assert "4 field(s)" in rendered
    assert "  tags: [video, captions]" in rendered


def test_view_invalid_skill_reports_errors_but_shows_fields(tmp_path):
    skill = write_raw(tmp_path, VALID.replace(
        "A useful demo skill for testing purposes.", "Too short."))
    report = read_frontmatter(skill)
    assert report.fields["description"] == "Too short."
    assert any("too short" in error for error in report.errors)
    assert main(["frontmatter", str(skill)]) == 1


def test_set_existing_and_new_fields_preserves_rest(tmp_path):
    text = ("---\n"
            "# keep this comment\n"
            "name: demo\n"
            "description: 'Quoted description, kept as written.'\n"
            "version: 0.1.0\n"
            "---\n"
            "\n"
            "# Demo\n"
            "\n"
            "Body with trailing spaces.  \n")
    skill = write_raw(tmp_path, text)
    report = edit_frontmatter(
        skill, {"version": "0.2.0", "author": "Jane Doe"})
    assert report.changed is True
    assert report.set_keys == ["version", "author"]
    assert report.fields["author"] == "Jane Doe"
    assert (skill / "SKILL.md").read_bytes() == (
        "---\n"
        "# keep this comment\n"
        "name: demo\n"
        "description: 'Quoted description, kept as written.'\n"
        "version: 0.2.0\n"
        "author: Jane Doe\n"
        "---\n"
        "\n"
        "# Demo\n"
        "\n"
        "Body with trailing spaces.  \n").encode("utf-8")


def test_set_tags_list_and_replace_block_list(tmp_path):
    text = VALID.replace("---\n\n# Demo",
                         "tags:\n  # about media\n  - video\n"
                         "  - captions\n---\n\n# Demo")
    skill = write_raw(tmp_path, text)
    report = edit_frontmatter(skill, {"tags": ["audio", "music"]})
    assert report.fields["tags"] == ["audio", "music"]
    assert (skill / "SKILL.md").read_text(encoding="utf-8") == \
        VALID.replace("---\n\n# Demo",
                      "tags: [audio, music]\n---\n\n# Demo")


def test_unset_field_and_block_list(tmp_path):
    text = VALID.replace("---\n\n# Demo",
                         "author: Jane\ntags:\n  - video\n"
                         "---\n\n# Demo")
    skill = write_raw(tmp_path, text)
    report = edit_frontmatter(skill, unset_keys=["author", "tags"])
    assert report.unset_keys == ["author", "tags"]
    assert (skill / "SKILL.md").read_text(encoding="utf-8") == VALID


def test_custom_field_warns_but_is_written(tmp_path):
    skill = write_raw(tmp_path, VALID)
    report = edit_frontmatter(skill, {"x-license": "MIT"})
    assert report.changed is True
    assert any("unknown frontmatter field 'x-license'" in warning
               for warning in report.warnings)
    assert "x-license: MIT" in \
        (skill / "SKILL.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("sets,unsets,match", [
    ({}, ["name"], "missing a 'name' field"),
    ({}, ["description"], "missing a 'description' field"),
    ({"name": "other"}, [], "does not match folder name"),
    ({"description": "Too short."}, [], "too short"),
    ({"tags": "video"}, [], "'tags' must be a list"),
    ({"tags": ["video", ""]}, [], "empty entry"),
    ({"author": ["Jane", "Jo"]}, [], "must be a single value"),
])
def test_invalid_result_refused_and_file_untouched(
        tmp_path, sets, unsets, match):
    skill = write_raw(tmp_path, VALID)
    before = (skill / "SKILL.md").read_bytes()
    with pytest.raises(SkillpackError, match=match):
        edit_frontmatter(skill, sets, unset_keys=unsets)
    assert (skill / "SKILL.md").read_bytes() == before


def test_edit_can_fix_an_invalid_skill(tmp_path):
    skill = write_raw(tmp_path, VALID.replace(
        "A useful demo skill for testing purposes.", "Too short."))
    report = edit_frontmatter(skill, {
        "description": "Now a proper description of the demo skill."})
    assert report.changed is True
    assert report.errors == []
    assert read_frontmatter(skill).errors == []


def test_noop_set_writes_nothing(tmp_path):
    skill = write_raw(tmp_path, VALID)
    inode = (skill / "SKILL.md").stat().st_ino
    report = edit_frontmatter(skill, {"name": "demo"})
    assert report.changed is False
    assert report.set_keys == []
    assert "nothing changed" in report.note
    assert (skill / "SKILL.md").stat().st_ino == inode


def test_refusals_for_bad_paths(tmp_path):
    with pytest.raises(SkillpackError, match="no such file"):
        read_frontmatter(tmp_path / "missing")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError, match="no SKILL.md"):
        read_frontmatter(empty)
    other = tmp_path / "notes.md"
    other.write_text(VALID, encoding="utf-8")
    with pytest.raises(SkillpackError, match="not a SKILL.md file"):
        read_frontmatter(other)


def test_symlinks_refused(tmp_path):
    skill = write_raw(tmp_path, VALID)
    link = tmp_path / "linked"
    link.symlink_to(skill, target_is_directory=True)
    with pytest.raises(SkillpackError, match="symlink"):
        read_frontmatter(link)
    with pytest.raises(SkillpackError, match="symlink"):
        edit_frontmatter(link / "SKILL.md", {"author": "Jane"})
    real = write_raw(tmp_path, VALID, folder="real")
    (real / "SKILL.md").unlink()
    (real / "SKILL.md").symlink_to(skill / "SKILL.md")
    with pytest.raises(SkillpackError, match="symlink"):
        edit_frontmatter(real, {"author": "Jane"})


def test_unparseable_frontmatter_refused(tmp_path):
    skill = write_raw(tmp_path, "# No frontmatter here\n")
    with pytest.raises(SkillpackError, match="does not parse"):
        read_frontmatter(skill)
    with pytest.raises(SkillpackError, match="does not parse"):
        edit_frontmatter(skill, {"author": "Jane"})


def test_bad_keys_values_and_conflicts(tmp_path):
    skill = write_raw(tmp_path, VALID)
    with pytest.raises(SkillpackError, match="bad frontmatter key"):
        edit_frontmatter(skill, {"not a key": "x"})
    with pytest.raises(SkillpackError, match="control characters"):
        edit_frontmatter(skill, {"author": "Jane\nDoe"})
    with pytest.raises(SkillpackError, match="both set and unset"):
        edit_frontmatter(skill, {"author": "Jane"},
                         unset_keys=["author"])
    with pytest.raises(SkillpackError, match="not there"):
        edit_frontmatter(skill, unset_keys=["author"])
    with pytest.raises(SkillpackError, match="nothing to edit"):
        edit_frontmatter(skill)
    assert (skill / "SKILL.md").read_text(encoding="utf-8") == VALID


def test_crlf_body_and_edited_line_preserved(tmp_path):
    text = VALID.replace("\n", "\r\n")
    skill = write_raw(tmp_path, text)
    edit_frontmatter(skill, {"author": "Jane"})
    result = (skill / "SKILL.md").read_bytes()
    assert result == text.replace(
        "---\r\n\r\n# Demo",
        "author: Jane\r\n---\r\n\r\n# Demo").encode("utf-8")


def test_empty_frontmatter_can_be_filled(tmp_path):
    skill = write_raw(tmp_path, "---\n---\n\n# Demo\n")
    assert read_frontmatter(skill).fields == {}
    report = edit_frontmatter(skill, {
        "name": "demo",
        "description": "A useful demo skill for testing purposes."})
    assert report.changed is True
    assert (skill / "SKILL.md").read_text(encoding="utf-8") == (
        "---\n"
        "name: demo\n"
        "description: A useful demo skill for testing purposes.\n"
        "---\n"
        "\n"
        "# Demo\n")


def test_permissions_kept_and_no_temp_files_left(tmp_path):
    skill = write_raw(tmp_path, VALID)
    os.chmod(skill / "SKILL.md", 0o640)
    edit_frontmatter(skill, {"author": "Jane"})
    mode = stat.S_IMODE((skill / "SKILL.md").stat().st_mode)
    assert mode == 0o640
    assert [p.name for p in skill.iterdir()] == ["SKILL.md"]


def test_value_parsing():
    assert parse_frontmatter_value("Jane Doe") == "Jane Doe"
    assert parse_frontmatter_value("[video, 'a, b']") == ["video", "a, b"]
    assert parse_frontmatter_value("[]") == []
    assert parse_frontmatter_value("'quoted'") == "quoted"
    with pytest.raises(SkillpackError, match="not a closed list"):
        parse_frontmatter_value("[video, captions")


def test_cli_edit_and_json(tmp_path, capsys):
    skill = write_raw(tmp_path, VALID)
    assert main(["frontmatter", str(skill),
                 "--set", "author=Jane Doe",
                 "--set", "tags=[video, captions]",
                 "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["changed"] is True
    assert data["set"] == ["author", "tags"]
    assert data["fields"]["tags"] == ["video", "captions"]
    assert main(["frontmatter", str(skill), "--unset", "author"]) == 0
    assert "updated: unset author" in capsys.readouterr().out
    assert main(["frontmatter", str(skill),
                 "--set", "author"]) == 1
    assert main(["frontmatter", str(skill),
                 "--set", "author=Jane", "--set", "author=Jo"]) == 1


def test_warnings_do_not_block_edit(tmp_path):
    skill = write_raw(tmp_path, VALID)
    report = edit_frontmatter(skill, {"version": "next"})
    assert report.changed is True
    assert any("not MAJOR.MINOR.PATCH" in warning
               for warning in report.warnings)
