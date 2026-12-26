"""Tests for ``skillpack anchors`` anchor-link checking (0.48.0)."""

import json
import os

import pytest

from skillpack import (AnchorHeading, AnchorLink, AnchorsReport,
                       SkillpackError, build_anchors,
                       extract_anchors, generate_completion,
                       render_anchors, write_anchors)
from skillpack.cli import main


def make_skill(root, name="alpha", body="", files=None):
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: A test skill. Use when testing.\n"
        f"---\n\n# {name}\n\n{body}", encoding="utf-8")
    for rel, content in (files or {}).items():
        target = d / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return d


def test_headings_get_github_slugs_and_duplicates_suffix():
    text = ("# What's New?\n\n## Setup\n\n## Setup\n\n## Setup\n\n"
            "## C++ & Rust\n\n## snake_case and-kebab\n")
    file = extract_anchors(text, source="a.md")
    assert [h.anchor for h in file.headings] == [
        "whats-new", "setup", "setup-1", "setup-2", "c--rust",
        "snake_case-and-kebab"]
    assert all(isinstance(h, AnchorHeading) for h in file.headings)
    assert [h.duplicate for h in file.headings] == [
        False, False, True, True, False, False]
    assert file.headings[2].base == "setup"
    assert [i.kind for i in file.issues] == [
        "duplicate_heading", "duplicate_heading"]
    assert "#setup-1, not #setup" in file.issues[0].message


def test_slug_collision_with_literal_suffixed_heading():
    # "Setup 1" slugs to setup-1, already taken by the second
    # "Setup"; GitHub numbering pushes it to setup-1-1.
    file = extract_anchors("## Setup\n\n## Setup\n\n## Setup 1\n")
    assert [h.anchor for h in file.headings] == [
        "setup", "setup-1", "setup-1-1"]


def test_setext_headings_and_inline_formatting():
    text = ("Title *One*\n===========\n\n"
            "## The `run` [step](https://example.com) **now**\n\n"
            "Sub heading\n-----------\n")
    file = extract_anchors(text)
    assert [(h.level, h.text, h.anchor) for h in file.headings] == [
        (1, "Title One", "title-one"),
        (2, "The run step now", "the-run-step-now"),
        (2, "Sub heading", "sub-heading")]


def test_unanchorable_heading_is_an_issue():
    file = extract_anchors("## !!!\n\n## Real\n")
    assert file.headings[0].anchor == ""
    assert [i.kind for i in file.issues] == ["unanchorable_heading"]


def test_same_file_links_ok_broken_case_and_suggestion():
    text = ("## Workflow\n\n"
            "[steps](#workflow) [case](#Workflow) "
            "[near](#workflo) [far](#nowhere-at-all)\n")
    file = extract_anchors(text, source="a.md")
    assert [link.status for link in file.links] == [
        "ok", "broken", "broken", "broken"]
    assert all(isinstance(link, AnchorLink) for link in file.links)
    assert file.links[0].column == 1
    assert file.links[1].suggestion == "workflow"
    assert file.links[2].suggestion == "workflow"
    assert file.links[3].suggestion is None
    assert file.headings[0].references == 1
    assert [i.kind for i in file.issues] == ["broken_anchor"] * 3
    assert "did you mean #workflow?" in file.issues[0].message


def test_duplicate_heading_link_lands_on_the_right_twin():
    text = ("## Setup\n\n## Setup\n\n"
            "[first](#setup) [second](#setup-1) [third](#setup-2)\n")
    file = extract_anchors(text)
    assert [link.status for link in file.links] == [
        "ok", "ok", "broken"]
    assert [h.references for h in file.headings] == [1, 1]


def test_empty_fragment_is_an_issue():
    file = extract_anchors("## Real\n\n[top](#) [file](other.md#)\n")
    assert [link.status for link in file.links] == ["empty", "empty"]
    assert [i.kind for i in file.issues] == [
        "empty_anchor", "empty_anchor"]


def test_percent_decoded_fragment_matches_unicode_heading():
    file = extract_anchors(
        "## Ünïcode Tïtle\n\n[link](#%C3%BCn%C3%AFcode-t%C3%AFtle)\n")
    assert file.links[0].fragment == "ünïcode-tïtle"
    assert file.links[0].status == "ok"


def test_reference_style_links_and_definitions():
    text = ("## Workflow\n\n"
            "[full][wf] [collapsed][] [shortcut] [missing][nope]\n\n"
            "[wf]: #workflow\n"
            "[collapsed]: #workflow \"Title\"\n"
            "[shortcut]: #workflow\n"
            "[wf]: #elsewhere\n")
    file = extract_anchors(text)
    assert [(link.text, link.status, link.style)
            for link in file.links] == [
        ("full", "ok", "reference"),
        ("collapsed", "ok", "reference"),
        ("shortcut", "ok", "reference"),
        ("missing", "unresolved", "reference")]
    assert file.links[0].reference == "wf"
    assert file.headings[0].references == 3
    kinds = [i.kind for i in file.issues]
    assert kinds == ["unresolved_reference", "duplicate_reference"]


def test_html_links_and_explicit_anchors():
    text = ('## Workflow\n\n<a id="custom"></a>\n'
            '<div name="legacy"></div>\n'
            '[a](#custom) [b](#legacy) '
            '<a href="#workflow">steps</a> '
            "<a href='#gone'>gone</a>\n")
    file = extract_anchors(text)
    assert [a.name for a in file.explicit_anchors] == [
        "custom", "legacy"]
    assert [(link.style, link.status) for link in file.links] == [
        ("inline", "ok"), ("inline", "ok"),
        ("html", "ok"), ("html", "broken")]
    assert file.links[2].text == ""


def test_non_anchor_links_are_ignored():
    text = ("## Workflow\n\n"
            "[ext](https://example.com/page#frag) "
            "[mail](mailto:a@example.com) "
            "[root](/docs/page.md#frag) "
            "[plain](other.md) [image](pic.png#frag) "
            "![alt](#workflow) [^1]\n\n"
            "[^1]: footnote text\n")
    file = extract_anchors(text)
    assert file.links == []
    assert file.issues == []


def test_frontmatter_fences_code_spans_comments_escaped_skipped():
    text = ("---\nname: x\ndescription: see [a](#nope)\n---\n"
            "# Title\n\n"
            "```\n## Not a heading\n[example](#nope)\n```\n\n"
            "`[span](#nope)` and \\[escaped](#nope)\n\n"
            "<!-- [hidden](#nope)\n## Also hidden\n-->\n\n"
            "[real](#title)\n")
    file = extract_anchors(text)
    assert [h.anchor for h in file.headings] == ["title"]
    assert [(link.text, link.status) for link in file.links] == [
        ("real", "ok")]
    assert file.issues == []


def test_cross_file_links_unchecked_in_bare_text():
    file = extract_anchors("[x](other.md#there) [y](#here)\n\n## Here\n")
    assert file.links[0].status == "unchecked"
    assert file.links[0].target_file == "other.md"
    assert file.links[1].status == "ok"


def test_build_skill_resolves_cross_file_links(tmp_path):
    skill = make_skill(
        tmp_path,
        body=("## Workflow\n\n[guide](guide.md#setup) "
              "[bad](guide.md#set-up) [gone](missing.md#x) "
              "[self](#workflow)\n"),
        files={"guide.md": "# Guide\n\n## Setup\n\n## Setup\n"})
    report = build_anchors(skill)
    assert isinstance(report, AnchorsReport)
    assert report.kind == "skill"
    by_target = {link.target: link for link in report.links}
    assert by_target["guide.md#setup"].status == "ok"
    assert by_target["guide.md#setup"].target_file == "guide.md"
    assert by_target["guide.md#set-up"].status == "broken"
    assert by_target["guide.md#set-up"].suggestion == "setup"
    assert by_target["missing.md#x"].status == "missing_file"
    assert by_target["#workflow"].status == "ok"
    summary = report.summary
    assert summary["files"] == 2 and summary["links"] == 4
    assert summary["ok"] == 2 and summary["broken"] == 1
    assert summary["missing_file"] == 1
    assert summary["cross_file"] == 3 and summary["same_file"] == 1
    assert summary["duplicate_headings"] == 1
    assert report.any_issues and report.any_broken
    guide = next(f for f in report.files if f.path == "guide.md")
    assert guide.headings[1].references == 1


def test_build_library_and_single_file(tmp_path):
    make_skill(tmp_path, "alpha", body="[b](../beta/SKILL.md#beta)\n")
    make_skill(tmp_path, "beta", body="## Workflow\n")
    report = build_anchors(tmp_path)
    assert report.kind == "library"
    assert report.links[0].status == "ok"
    assert report.links[0].target_file == "beta/SKILL.md"
    single = build_anchors(tmp_path / "alpha" / "SKILL.md")
    assert single.kind == "file"
    assert single.files[0].path == "SKILL.md"
    # The sibling is outside the single file but still checked.
    assert single.links[0].status == "ok"


def test_cross_file_query_and_encoded_path(tmp_path):
    skill = make_skill(
        tmp_path, body="[x](my%20guide.md?plain=1#setup)\n",
        files={"my guide.md": "## Setup\n"})
    report = build_anchors(skill)
    assert report.links[0].status == "ok"
    assert report.links[0].target_file == "my guide.md"


def test_clean_report_has_no_issues(tmp_path):
    skill = make_skill(tmp_path, body="## Workflow\n\n[steps](#workflow)\n")
    report = build_anchors(skill)
    assert not report.any_issues and not report.any_broken
    rendered = render_anchors(report)
    assert "0 broken" in rendered and "— ok" in rendered
    assert report.summary["referenced_headings"] == 1


def test_render_shows_headings_links_and_issues(tmp_path):
    skill = make_skill(
        tmp_path, body="## Workflow\n\n## Workflow\n\n[bad](#nope)\n")
    rendered = render_anchors(build_anchors(skill))
    assert "#workflow — 'Workflow' (level 2, line 8)" in rendered
    assert "#workflow-1 — 'Workflow' (level 2, line 10) [duplicate]" \
        in rendered
    assert "SKILL.md:12: [bad](#nope) — broken" in rendered
    assert "issue line 10:" in rendered


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError):
        build_anchors(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("# Title\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_anchors(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_anchors(empty)


def test_symlinks_not_followed_and_caches_excluded(tmp_path):
    skill = make_skill(
        tmp_path, body="[linked](linked.md#outside) [real](#alpha)\n",
        files={"__pycache__/cached.md": "## Cached\n",
               ".git/hidden.md": "## Hidden\n"})
    outside = tmp_path / "outside.md"
    outside.write_text("## Outside\n", encoding="utf-8")
    try:
        os.symlink(outside, skill / "linked.md")
        os.symlink(skill, tmp_path / "linked-skill")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    report = build_anchors(skill)
    assert [f.path for f in report.files] == ["SKILL.md"]
    by_target = {link.target: link for link in report.links}
    assert by_target["linked.md#outside"].status == "symlinked_target"
    assert by_target["#alpha"].status == "ok"
    with pytest.raises(SkillpackError):
        build_anchors(tmp_path / "linked-skill")
    with pytest.raises(SkillpackError):
        build_anchors(skill / "linked.md")


def test_unreadable_file_is_an_error_not_a_stop(tmp_path):
    skill = make_skill(
        tmp_path, body="[x](broken.md#there) [self](#alpha)\n",
        files={"broken.md": b"\xff\xfe ## There\n"})
    report = build_anchors(skill)
    assert report.summary["errors"] == 1
    by_target = {link.target: link for link in report.links}
    assert by_target["broken.md#there"].status == "unreadable_target"
    assert by_target["#alpha"].status == "ok"
    assert "could not be read" in render_anchors(report)


def test_cli_text_json_and_strict_exit_codes(tmp_path, capsys):
    skill = make_skill(tmp_path, body="## Workflow\n\n[steps](#workflow)\n")
    assert main(["anchors", str(skill)]) == 0
    assert "— ok" in capsys.readouterr().out
    assert main(["anchors", str(skill), "--strict"]) == 0
    capsys.readouterr()
    (skill / "SKILL.md").write_text(
        (skill / "SKILL.md").read_text(encoding="utf-8")
        + "[bad](#nope)\n", encoding="utf-8")
    assert main(["anchors", str(skill)]) == 0
    capsys.readouterr()
    assert main(["anchors", str(skill), "--strict"]) == 1
    capsys.readouterr()
    assert main(["anchors", str(skill), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["kind"] == "skill"
    assert payload["summary"]["links"] == 2
    assert payload["summary"]["broken"] == 1
    link = payload["files"][0]["links"][1]
    assert link["status"] == "broken" and link["fragment"] == "nope"
    heading = payload["files"][0]["headings"][1]
    assert heading["anchor"] == "workflow"
    assert heading["references"] == 1


def test_cli_duplicate_heading_fails_strict(tmp_path, capsys):
    skill = make_skill(tmp_path, body="## Workflow\n\n## Workflow\n")
    assert main(["anchors", str(skill)]) == 0
    capsys.readouterr()
    assert main(["anchors", str(skill), "--strict"]) == 1
    capsys.readouterr()


def test_cli_bad_path_exits_1(tmp_path, capsys):
    assert main(["anchors", str(tmp_path / "nope")]) == 1
    assert "error:" in capsys.readouterr().err


def test_write_output_atomically_and_json(tmp_path, capsys):
    skill = make_skill(tmp_path, body="## Workflow\n\n[steps](#workflow)\n")
    out = tmp_path / "reports" / "anchors.txt"
    assert main(["anchors", str(skill), "-o", str(out)]) == 0
    assert "1 anchor link(s)" in capsys.readouterr().out
    assert "[steps](#workflow) — ok" in out.read_text(encoding="utf-8")
    assert not list(out.parent.glob("*.tmp"))
    report = build_anchors(skill)
    json_out = write_anchors(report, tmp_path / "anchors.json",
                             as_json=True)
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["summary"]["ok"] == 1
    # Overwriting an existing non-source file keeps its permissions.
    json_out.chmod(0o640)
    write_anchors(report, json_out)
    assert json_out.stat().st_mode & 0o777 == 0o640


def test_write_refuses_to_overwrite_source(tmp_path):
    skill = make_skill(tmp_path, body="## Workflow\n",
                       files={"notes.md": "## Notes\n"})
    report = build_anchors(skill)
    for target in (skill / "SKILL.md", skill / "notes.md"):
        before = target.read_text(encoding="utf-8")
        with pytest.raises(SkillpackError):
            write_anchors(report, target)
        assert target.read_text(encoding="utf-8") == before
    with pytest.raises(SkillpackError):
        write_anchors(report, skill / "sub" / ".." / "SKILL.md")
    single = build_anchors(skill / "SKILL.md")
    with pytest.raises(SkillpackError):
        write_anchors(single, skill / "SKILL.md")
    written = write_anchors(report, skill / "anchors-report.txt")
    assert written.exists()


def test_write_refuses_symlinked_destination(tmp_path):
    skill = make_skill(tmp_path, body="## Workflow\n")
    target = tmp_path / "target.txt"
    target.write_text("original\n", encoding="utf-8")
    link = tmp_path / "link.txt"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        write_anchors(build_anchors(skill), link)
    assert target.read_text(encoding="utf-8") == "original\n"


def test_cli_output_refusing_source_exits_1(tmp_path, capsys):
    skill = make_skill(tmp_path, body="## Workflow\n")
    before = (skill / "SKILL.md").read_text(encoding="utf-8")
    assert main(["anchors", str(skill), "-o",
                 str(skill / "SKILL.md")]) == 1
    assert "refusing to overwrite" in capsys.readouterr().err
    assert (skill / "SKILL.md").read_text(encoding="utf-8") == before


def test_completion_includes_anchors():
    for shell in ("bash", "zsh", "fish"):
        assert "anchors" in generate_completion(shell)
