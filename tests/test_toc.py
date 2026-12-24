"""Tests for ``skillpack toc`` table-of-contents generation (0.37.0).

One skill folder or a whole library: GitHub-style anchors
(lowercase, punctuation stripped, spaces to hyphens, duplicates
suffixed in document order counting the H1 and deeper headings),
headings in fenced code/frontmatter/existing TOC blocks skipped,
--max-depth, print by default, --write marker insert/refresh
(idempotent, atomic, symlink-refusing, malformed markers leave
the file untouched), --json, completion from the parser.
"""

import json
import os
import stat

import pytest

from skillpack import (DEFAULT_TOC_MAX_DEPTH, SUPPORTED_SHELLS, TOC_END,
                       TOC_START, SkillpackError, extract_headings,
                       generate_completion, generate_toc, github_anchor,
                       insert_toc, render_toc)
from skillpack.cli import main


def write(folder, text):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    return folder


SKILL = ("---\n"
         "name: alpha\n"
         "description: Use when demoing things well.\n"
         "---\n"
         "\n"
         "# Alpha\n"
         "\n"
         "Intro.\n"
         "\n"
         "## Workflow\n"
         "\n"
         "### Step one\n"
         "\n"
         "## Rules\n")
TOC = ("- [Workflow](#workflow)\n"
       "  - [Step one](#step-one)\n"
       "- [Rules](#rules)\n")


def test_github_anchor_rules():
    assert github_anchor("Workflow") == "workflow"
    assert github_anchor("What's new?") == "whats-new"
    assert github_anchor("C++ & Rust") == "c--rust"
    assert github_anchor("snake_case and-kebab") == "snake_case-and-kebab"
    assert github_anchor("Step 1: Setup!") == "step-1-setup"
    assert github_anchor("Ünïcode Tïtle") == "ünïcode-tïtle"


def test_extract_headings_basic_and_h1_excluded():
    entries = extract_headings(SKILL)
    assert [(e.level, e.text, e.anchor) for e in entries] == [
        (2, "Workflow", "workflow"),
        (3, "Step one", "step-one"),
        (2, "Rules", "rules"),
    ]
    assert render_toc(entries) == TOC
    assert entries[0].line == 10


def test_duplicate_headings_suffixed_in_order():
    text = "# T\n\n## Setup\n\n## Setup\n\n### Setup\n\n## Setup\n"
    anchors = [e.anchor for e in extract_headings(text)]
    assert anchors == ["setup", "setup-1", "setup-2", "setup-3"]


def test_anchor_numbering_counts_h1_and_deeper_headings():
    # GitHub numbers every heading, so a duplicate H1 or a heading
    # below --max-depth still consumes its suffix slot.
    text = ("# Setup\n\n## Setup\n\n#### Setup\n\n## Setup\n")
    entries = extract_headings(text, max_depth=3)
    assert [e.anchor for e in entries] == ["setup-1", "setup-3"]


def test_headings_in_fenced_code_skipped():
    text = ("# T\n\n## Real\n\n```markdown\n## Fake\n```\n\n"
            "~~~\n## Also fake\n~~~~\n\n## Real two\n")
    assert [e.text for e in extract_headings(text)] == \
        ["Real", "Real two"]


def test_unclosed_fence_swallows_rest():
    text = "# T\n\n## Real\n\n```\n## Hidden\n"
    assert [e.text for e in extract_headings(text)] == ["Real"]


def test_frontmatter_and_indented_code_skipped():
    text = ("---\nname: x\ndescription: d\n---\n\n# T\n\n"
            "    ## Indented code\n\n## Real\n")
    assert [e.text for e in extract_headings(text)] == ["Real"]


def test_inline_formatting_reduced_to_plain_text():
    text = ("# T\n\n## The `run` **step** and [a link](https://x.y)\n\n"
            "## ![icon](i.png) <em>Styled</em> heading ##\n")
    entries = extract_headings(text)
    assert entries[0].text == "The run step and a link"
    assert entries[0].anchor == "the-run-step-and-a-link"
    assert entries[1].text == "icon Styled heading"


def test_max_depth_respected_and_validated():
    text = "# T\n\n## A\n\n### B\n\n#### C\n\n##### D\n\n###### E\n"
    assert [e.text for e in extract_headings(text)] == ["A", "B"]
    assert DEFAULT_TOC_MAX_DEPTH == 3
    assert [e.text for e in extract_headings(text, max_depth=6)] == \
        ["A", "B", "C", "D", "E"]
    assert extract_headings(text, max_depth=1) == []
    for bad in (0, 7, -1):
        with pytest.raises(SkillpackError):
            extract_headings(text, max_depth=bad)


def test_insert_toc_after_h1_and_idempotent():
    out = insert_toc(SKILL)
    assert out == SKILL.replace(
        "# Alpha\n\nIntro.\n",
        f"# Alpha\n\n{TOC_START}\n{TOC}{TOC_END}\n\nIntro.\n")
    assert insert_toc(out) == out
    # The TOC block's own lines are not re-scanned as headings.
    assert [e.text for e in extract_headings(out)] == \
        ["Workflow", "Step one", "Rules"]


def test_insert_toc_refreshes_existing_markers():
    stale = SKILL.replace("Intro.\n",
                          f"{TOC_START}\n- [Old](#old)\n{TOC_END}\n\n"
                          "Intro.\n")
    out = insert_toc(stale)
    assert "- [Old](#old)" not in out
    assert f"{TOC_START}\n{TOC}{TOC_END}" in out
    assert insert_toc(out) == out


def test_insert_toc_without_h1_goes_after_frontmatter():
    text = ("---\nname: x\ndescription: d\n---\n\n## Only\n\nBody.\n")
    out = insert_toc(text)
    assert out.index(TOC_START) < out.index("## Only")
    assert insert_toc(out) == out
    bare = "## Only\n\nBody.\n"
    assert insert_toc(bare).startswith(TOC_START)


@pytest.mark.parametrize("markers", [
    f"{TOC_START}\n- [x](#x)\n",                       # lone start
    f"- [x](#x)\n{TOC_END}\n",                         # lone end
    f"{TOC_END}\n{TOC_START}\n",                       # reversed
    f"{TOC_START}\n{TOC_START}\n{TOC_END}\n",          # duplicated
])
def test_malformed_markers_refused(markers):
    with pytest.raises(SkillpackError, match="malformed TOC markers"):
        insert_toc("# T\n\n" + markers + "\n## A\n")


def test_markers_inside_code_fence_are_examples():
    text = ("# T\n\n```\n" + TOC_START + "\n" + TOC_END + "\n```\n\n"
            "## A\n")
    out = insert_toc(text)
    assert out.count(TOC_START) == 2  # example kept, real block added
    assert insert_toc(out) == out


def test_generate_toc_print_mode_writes_nothing(tmp_path):
    folder = write(tmp_path / "alpha", SKILL)
    report = generate_toc(folder)
    assert report.kind == "skill" and not report.write
    skill = report.skills[0]
    assert skill.name == "alpha" and skill.status == "ok"
    assert skill.markdown == TOC
    assert (folder / "SKILL.md").read_text() == SKILL
    assert report.summary == {"skills": 1, "entries": 3, "written": 0,
                              "unchanged": 0, "errors": 0}


def test_generate_toc_write_then_unchanged(tmp_path):
    folder = write(tmp_path / "alpha", SKILL)
    first = generate_toc(folder, write=True)
    assert first.skills[0].status == "written"
    assert first.skills[0].changed
    written = (folder / "SKILL.md").read_text()
    assert TOC_START in written
    mtime = (folder / "SKILL.md").stat().st_mtime_ns
    second = generate_toc(folder, write=True)
    assert second.skills[0].status == "unchanged"
    assert (folder / "SKILL.md").read_text() == written
    assert (folder / "SKILL.md").stat().st_mtime_ns == mtime


def test_write_preserves_crlf_and_permissions(tmp_path):
    folder = write(tmp_path / "alpha", SKILL.replace("\n", "\r\n"))
    os.chmod(folder / "SKILL.md", 0o640)
    generate_toc(folder, write=True)
    raw = (folder / "SKILL.md").read_bytes()
    assert b"\r\n" in raw and raw.count(b"\n") == raw.count(b"\r\n")
    mode = stat.S_IMODE((folder / "SKILL.md").stat().st_mode)
    assert mode == 0o640
    assert generate_toc(folder, write=True).skills[0].status == \
        "unchanged"


def test_library_mode_sorted_hidden_skipped(tmp_path):
    write(tmp_path / "beta", SKILL.replace("alpha", "beta")
          .replace("# Alpha", "# Beta"))
    write(tmp_path / "alpha", SKILL)
    write(tmp_path / ".hidden", SKILL)
    (tmp_path / "not-a-skill").mkdir()
    report = generate_toc(tmp_path, write=True)
    assert report.kind == "library"
    assert [s.name for s in report.skills] == ["alpha", "beta"]
    assert report.summary["written"] == 2
    assert report.summary["entries"] == 6


def test_per_skill_error_leaves_file_and_others_continue(tmp_path):
    bad = "# Bad\n\n" + TOC_START + "\n\n## A\n"
    write(tmp_path / "bad", bad)
    write(tmp_path / "alpha", SKILL)
    report = generate_toc(tmp_path, write=True)
    by_name = {s.name: s for s in report.skills}
    assert by_name["bad"].status == "error"
    assert "malformed TOC markers" in by_name["bad"].error
    assert (tmp_path / "bad" / "SKILL.md").read_text() == bad
    assert by_name["alpha"].status == "written"
    assert report.summary["errors"] == 1


def test_symlinked_skill_refused_on_write(tmp_path):
    real = write(tmp_path / "real", SKILL)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    # Printing through a link is fine; writing is refused.
    assert generate_toc(link).skills[0].status == "ok"
    report = generate_toc(link, write=True)
    assert report.skills[0].status == "error"
    assert "symlink" in report.skills[0].error
    assert (real / "SKILL.md").read_text() == SKILL


def test_symlinked_skill_file_refused_on_write(tmp_path):
    target = tmp_path / "elsewhere.md"
    target.write_text(SKILL)
    folder = tmp_path / "alpha"
    folder.mkdir()
    (folder / "SKILL.md").symlink_to(target)
    report = generate_toc(folder, write=True)
    assert report.skills[0].status == "error"
    assert "symlink" in report.skills[0].error
    assert target.read_text() == SKILL


def test_no_headings_empty_toc(tmp_path):
    folder = write(tmp_path / "alpha",
                   "---\nname: alpha\ndescription: d\n---\n\n"
                   "# Alpha\n\nNo sections.\n")
    report = generate_toc(folder)
    assert report.skills[0].entries == []
    assert report.skills[0].markdown == ""
    assert render_toc([]) == ""


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError, match="not a directory"):
        generate_toc(tmp_path / "missing")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError, match="no SKILL.md"):
        generate_toc(empty)
    with pytest.raises(SkillpackError, match="max depth"):
        generate_toc(empty, max_depth=9)


def test_cli_print_write_json_and_exit_codes(tmp_path, capsys):
    folder = write(tmp_path / "alpha", SKILL)
    assert main(["toc", str(folder)]) == 0
    assert capsys.readouterr().out == TOC
    assert (folder / "SKILL.md").read_text() == SKILL

    assert main(["toc", str(folder), "--max-depth", "2"]) == 0
    assert capsys.readouterr().out == \
        "- [Workflow](#workflow)\n- [Rules](#rules)\n"

    assert main(["toc", str(folder), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["kind"] == "skill" and data["max_depth"] == 3
    assert data["summary"]["entries"] == 3
    assert data["skills"][0]["entries"][1] == {
        "level": 3, "text": "Step one", "anchor": "step-one",
        "line": 12}
    assert data["skills"][0]["markdown"] == TOC

    assert main(["toc", str(folder), "--write"]) == 0
    out = capsys.readouterr().out
    assert "toc: alpha: written (3 entries)" in out
    assert "1 written, 0 unchanged, 0 error(s)" in out
    assert main(["toc", str(folder), "--write"]) == 0
    assert "already up to date" in capsys.readouterr().out

    assert main(["toc", str(folder), "--max-depth", "9"]) == 1
    assert "max depth" in capsys.readouterr().err
    assert main(["toc", str(tmp_path / "missing")]) == 1


def test_cli_library_print_separators_and_error_exit(tmp_path, capsys):
    write(tmp_path / "alpha", SKILL)
    write(tmp_path / "bad", "# Bad\n\n" + TOC_END + "\n\n## A\n")
    assert main(["toc", str(tmp_path), "--write"]) == 1
    out = capsys.readouterr().out
    assert "toc: alpha: written" in out
    assert "toc: bad: error:" in out
    assert main(["toc", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "<!-- skillpack toc: alpha -->" in out
    assert "<!-- skillpack toc: bad -->" in out


def test_completion_includes_toc():
    for shell in SUPPORTED_SHELLS:
        script = generate_completion(shell)
        assert "toc" in script
        assert "--max-depth" in script or "max-depth" in script
