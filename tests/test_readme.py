"""Tests for ``skillpack readme`` README generation (0.33.0).

One skill folder or a whole library: title/description/details
from frontmatter, generic usage hint, file listing with sizes
(caches and the README itself excluded), deterministic and
Markdown-escaped, invalid skills generated with a Validation
section (exit 1), --write refusing to overwrite without --force,
--json for tooling, completion from the parser.
"""

import json

import pytest

from skillpack import (README_FILENAME, SUPPORTED_SHELLS, SkillpackError,
                       build_readme, generate_completion,
                       render_skill_readme, write_readme)
from skillpack.cli import build_parser, main


def write(folder, frontmatter="", body="# Demo\n\nDo the thing well.\n"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\n{frontmatter}---\n\n{body}",
        encoding="utf-8")
    return folder


FULL = ("description: Use when demoing. Does the thing well.\n"
        "version: 1.2.0\nauthor: Ada\ntags: [demo, sample]\n")
DESC = "description: Use when demoing. Does the thing well.\n"


def test_single_skill_readme_contents(tmp_path):
    folder = write(tmp_path / "alpha", FULL)
    (folder / "examples").mkdir()
    (folder / "examples" / "one.md").write_text("x" * 10,
                                                encoding="utf-8")
    report = build_readme(folder)
    assert report.kind == "skill" and report.path == folder
    assert report.summary == {"skills": 1, "valid": 1, "invalid": 0,
                              "written": 0, "skipped": 0}
    skill = report.skills[0]
    assert skill.name == "alpha" and skill.ok
    assert skill.status == "generated" and skill.reason is None
    assert skill.readme_path == folder / README_FILENAME
    page = skill.to_markdown()
    assert page.startswith("# alpha\n\nUse when demoing.")
    assert "- **Version:** 1.2.0" in page
    assert "- **Author:** Ada" in page
    assert "- **Tags:** `demo`, `sample`" in page
    assert "skillpack install ./alpha" in page
    assert "skillpack validate ./alpha" in page
    assert "`SKILL.md` — " in page and "(skill instructions)" in page
    assert "`examples/one.md` — 10 bytes" in page
    assert "## Validation" not in page
    assert page.endswith("_\n")
    # No local path or timestamp: safe to commit in the skill folder.
    assert str(tmp_path) not in page
    assert render_skill_readme(folder) == page


def test_minimal_skill_omits_details_section(tmp_path):
    folder = write(tmp_path / "alpha", DESC)
    page = render_skill_readme(folder)
    assert "## Details" not in page
    assert "## Usage" in page and "## Files" in page


def test_details_section_only_declared_fields(tmp_path):
    folder = write(tmp_path / "alpha", DESC + "author: Ada\n")
    page = render_skill_readme(folder)
    assert "- **Author:** Ada" in page
    assert "**Version:**" not in page and "**Tags:**" not in page


def test_invalid_skill_still_generated_with_validation_section(tmp_path):
    folder = write(tmp_path / "alpha", "description: Too short.\n")
    report = build_readme(folder)
    skill = report.skills[0]
    assert not skill.ok and report.summary["invalid"] == 1
    page = skill.markdown
    # The declared (too short) description is still shown.
    assert "Too short." in page
    assert "## Validation" in page
    assert "does not currently pass" in page
    assert "description is too short" in page


def test_unparseable_frontmatter_falls_back_to_folder(tmp_path):
    folder = tmp_path / "alpha"
    folder.mkdir()
    (folder / "SKILL.md").write_text("no frontmatter here\n",
                                     encoding="utf-8")
    skill = build_readme(folder).skills[0]
    assert skill.name == "alpha" and not skill.ok
    assert skill.description is None
    assert "_No description declared in `SKILL.md`._" in skill.markdown
    assert "frontmatter:" in skill.markdown


def test_title_uses_frontmatter_name_on_mismatch(tmp_path):
    folder = tmp_path / "alpha"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "---\nname: beta\n" + DESC + "---\n\n# Demo\n", encoding="utf-8")
    skill = build_readme(folder).skills[0]
    assert skill.name == "beta" and not skill.ok
    assert skill.markdown.startswith("# beta\n")
    # The install hint still names the real folder.
    assert "skillpack install ./alpha" in skill.markdown


def test_user_content_is_markdown_escaped(tmp_path):
    folder = write(
        tmp_path / "alpha",
        "description: Use [this](https://example.com) *now* "
        "<script>alert(1)</script> `code` back\\slash please.\n"
        "author: Ada <b>Lovelace</b>\n"
        "tags: [vi`deo, budget]\n")
    page = render_skill_readme(folder)
    assert "\\[this\\]" in page and "[this](" not in page
    assert "\\*now\\*" in page
    assert "\\<script\\>" in page and "<script>" not in page
    assert "\\`code\\`" in page
    assert "back\\\\slash" in page
    assert "Ada \\<b\\>Lovelace\\</b\\>" in page
    # Backticks cannot break out of a tag's code span.
    assert "`video`" in page and "vi`deo" not in page


def test_file_listing_sorted_sized_and_caches_excluded(tmp_path):
    folder = write(tmp_path / "alpha", DESC)
    (folder / "b.txt").write_text("x", encoding="utf-8")
    (folder / "a.txt").write_text("yy", encoding="utf-8")
    for junk in ("__pycache__/m.pyc", ".git/config",
                 ".pytest_cache/v", ".mypy_cache/v", ".ruff_cache/v",
                 ".DS_Store", "Thumbs.db", "old.pyo", "old.pyc"):
        path = folder / junk
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("junk", encoding="utf-8")
    (folder / README_FILENAME).write_text("old readme", encoding="utf-8")
    skill = build_readme(folder).skills[0]
    paths = [entry.path for entry in skill.files]
    assert paths == ["SKILL.md", "a.txt", "b.txt"]
    assert "`a.txt` — 2 bytes" in skill.markdown
    assert "`b.txt` — 1 byte\n" in skill.markdown
    # The README never lists itself, so regeneration is stable.
    assert README_FILENAME not in skill.markdown.split("## Files")[1] \
        .split("---")[0]


def test_library_detection_sorted_and_skips_non_skills(tmp_path):
    write(tmp_path / "beta", DESC)
    write(tmp_path / "alpha", DESC)
    write(tmp_path / ".hidden", DESC)
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "plain.md").write_text("x", encoding="utf-8")
    (tmp_path / "loose.txt").write_text("x", encoding="utf-8")
    report = build_readme(tmp_path)
    assert report.kind == "library"
    assert [s.name for s in report.skills] == ["alpha", "beta"]
    assert report.summary["skills"] == 2


def test_skill_folder_takes_precedence_over_library(tmp_path):
    folder = write(tmp_path / "alpha", DESC)
    write(folder / "inner", DESC)
    report = build_readme(folder)
    assert report.kind == "skill"
    assert [s.name for s in report.skills] == ["alpha"]


def test_bad_paths_are_errors(tmp_path, capsys):
    with pytest.raises(SkillpackError):
        build_readme(tmp_path / "missing")
    plain = tmp_path / "file.txt"
    plain.write_text("x", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_readme(plain)
    with pytest.raises(SkillpackError, match="no skill folders"):
        build_readme(tmp_path)
    with pytest.raises(SkillpackError, match="not a skill folder"):
        render_skill_readme(tmp_path)
    assert main(["readme", str(tmp_path / "missing")]) == 1
    assert "error:" in capsys.readouterr().err


def test_write_single_then_refuse_overwrite_then_force(tmp_path):
    folder = write(tmp_path / "alpha", DESC)
    report = write_readme(folder)
    skill = report.skills[0]
    assert skill.status == "written" and skill.reason is None
    assert report.summary["written"] == 1
    written = (folder / README_FILENAME).read_text(encoding="utf-8")
    assert written == skill.markdown
    # Regenerating after writing is byte-identical (no self-listing).
    assert render_skill_readme(folder) == written

    (folder / README_FILENAME).write_text("mine\n", encoding="utf-8")
    report = write_readme(folder)
    assert report.skills[0].status == "skipped"
    assert "--force" in report.skills[0].reason
    assert (folder / README_FILENAME).read_text(
        encoding="utf-8") == "mine\n"

    report = write_readme(folder, force=True)
    assert report.skills[0].status == "written"
    assert (folder / README_FILENAME).read_text(
        encoding="utf-8") == written


def test_write_library_mixed_skips_do_not_stop_rest(tmp_path, capsys):
    write(tmp_path / "alpha", DESC)
    beta = write(tmp_path / "beta", DESC)
    (beta / README_FILENAME).write_text("mine\n", encoding="utf-8")
    assert main(["readme", str(tmp_path), "--write"]) == 1
    out = capsys.readouterr().out
    assert "readme: alpha -> " in out and "(written)" in out
    assert "readme: beta -> " in out and "skipped" in out
    assert "2 skill(s), 1 written, 1 skipped, 0 invalid" in out
    assert (tmp_path / "alpha" / README_FILENAME).is_file()
    assert (beta / README_FILENAME).read_text(encoding="utf-8") == "mine\n"
    assert main(["readme", str(tmp_path), "--write", "--force"]) == 0
    assert (beta / README_FILENAME).read_text(
        encoding="utf-8").startswith("# beta\n")


def test_write_invalid_skill_still_writes_and_exits_1(tmp_path, capsys):
    folder = write(tmp_path / "alpha", "description: Too short.\n")
    assert main(["readme", str(folder), "--write"]) == 1
    out = capsys.readouterr().out
    assert "(written; invalid" in out
    assert "## Validation" in (folder / README_FILENAME).read_text(
        encoding="utf-8")


def test_symlinked_readme_never_written_through(tmp_path):
    folder = write(tmp_path / "alpha", DESC)
    target = tmp_path / "elsewhere.md"
    target.write_text("mine\n", encoding="utf-8")
    try:
        (folder / README_FILENAME).symlink_to(target)
    except OSError:
        pytest.skip("symlinks not supported here")
    report = write_readme(folder, force=True)
    assert report.skills[0].status == "skipped"
    assert "symlink" in report.skills[0].reason
    assert target.read_text(encoding="utf-8") == "mine\n"


def test_symlinked_library_subfolder_previewed_not_written(tmp_path):
    real = write(tmp_path / "real", DESC)
    library = tmp_path / "library"
    library.mkdir()
    try:
        (library / "alpha").symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks not supported here")
    report = build_readme(library)
    assert report.skills[0].status == "generated"
    report = write_readme(library, force=True)
    assert report.skills[0].status == "skipped"
    assert "symlink" in report.skills[0].reason
    assert not (real / README_FILENAME).exists()


def test_readme_directory_is_skipped(tmp_path):
    folder = write(tmp_path / "alpha", DESC)
    (folder / README_FILENAME).mkdir()
    report = write_readme(folder, force=True)
    assert report.skills[0].status == "skipped"
    assert "directory" in report.skills[0].reason


def test_cli_single_prints_stdout_writes_nothing(tmp_path, capsys):
    folder = write(tmp_path / "alpha", FULL)
    assert main(["readme", str(folder)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# alpha\n")
    assert not (folder / README_FILENAME).exists()


def test_cli_library_preview_separators_writes_nothing(tmp_path, capsys):
    write(tmp_path / "beta", DESC)
    write(tmp_path / "alpha", DESC)
    assert main(["readme", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "<!-- skillpack readme: alpha -->" in out
    assert "<!-- skillpack readme: beta -->" in out
    assert out.index("# alpha") < out.index("# beta")
    assert not (tmp_path / "alpha" / README_FILENAME).exists()
    assert not (tmp_path / "beta" / README_FILENAME).exists()


def test_cli_invalid_preview_exits_1_but_prints(tmp_path, capsys):
    folder = write(tmp_path / "alpha", "description: Too short.\n")
    assert main(["readme", str(folder)]) == 1
    assert "## Validation" in capsys.readouterr().out


def test_cli_json_generated_and_written(tmp_path, capsys):
    write(tmp_path / "alpha", FULL)
    assert main(["readme", str(tmp_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["kind"] == "library" and data["path"] == str(tmp_path)
    assert data["summary"] == {"skills": 1, "valid": 1, "invalid": 0,
                               "written": 0, "skipped": 0}
    skill = data["skills"][0]
    assert skill["name"] == "alpha" and skill["status"] == "generated"
    assert skill["readme"] == str(tmp_path / "alpha" / README_FILENAME)
    assert skill["version"] == "1.2.0" and skill["tags"] == ["demo",
                                                             "sample"]
    assert skill["files"][0]["path"] == "SKILL.md"

    assert main(["readme", str(tmp_path), "--write", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["written"] == 1
    assert data["skills"][0]["status"] == "written"
    assert data["skills"][0]["reason"] is None


def test_warnings_alone_do_not_fail(tmp_path, capsys):
    folder = write(tmp_path / "alpha", DESC + "bogus: field\n")
    skill = build_readme(folder).skills[0]
    assert skill.ok and skill.warnings
    assert "## Validation" not in skill.markdown
    assert main(["readme", str(folder)]) == 0
    capsys.readouterr()


def test_deterministic_across_builds(tmp_path):
    write(tmp_path / "beta", FULL)
    write(tmp_path / "alpha", DESC)
    first = build_readme(tmp_path).to_dict()
    second = build_readme(str(tmp_path)).to_dict()
    assert first == second
    pages = [s.markdown for s in build_readme(tmp_path).skills]
    assert pages == [s.markdown for s in build_readme(tmp_path).skills]


def test_folder_name_with_space_is_shell_quoted(tmp_path):
    folder = tmp_path / "my skill"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "---\nname: my skill\n" + DESC + "---\n\n# Demo\n",
        encoding="utf-8")
    assert "skillpack install './my skill'" in render_skill_readme(folder)


def test_completion_picks_up_readme_from_parser():
    for shell in SUPPORTED_SHELLS:
        script = generate_completion(shell, build_parser())
        assert "readme" in script
        if shell in ("bash", "zsh"):
            assert "readme)" in script
        # bash/zsh spell long flags --force; fish uses -l force.
        flags = ("-l write", "-l force", "-l json") if shell == "fish" \
            else ("--write", "--force", "--json")
        for flag in flags:
            assert flag in script
