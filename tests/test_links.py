"""Tests for ``skillpack links`` link inventory/checking (0.49.0)."""

import json
import os
import stat

import pytest

from skillpack import (LinkEntry, LinkIssue, LinkReference, LinksFile,
                       LinksReport, SkillpackError, build_links,
                       check_links, extract_links, generate_completion,
                       render_links, write_links)
from skillpack.cli import build_parser, main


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


def test_classification_and_legacy_kinds(tmp_path):
    d = make_skill(tmp_path, body=(
        "## Deep Dive\n\n"
        "[guide](guide.md) [gone](nope.md) [web](https://example.com) "
        "[jump](#deep-dive) [bad](#nope) [mail](mailto:a@b.c) "
        "[call](tel:+123) [cdn](//cdn.example.com/x)\n"),
        files={"guide.md": "# Guide\n"})
    report = check_links(d)
    assert isinstance(report, LinksReport)
    assert report.kind == "skill"
    assert all(isinstance(link, LinkEntry) for link in report.links)
    kinds = {link.target: link.kind for link in report.links}
    assert kinds == {"guide.md": "internal", "nope.md": "broken",
                     "https://example.com": "external",
                     "#deep-dive": "anchor", "#nope": "broken-anchor",
                     "mailto:a@b.c": "external", "tel:+123": "external",
                     "//cdn.example.com/x": "external"}
    categories = {link.target: link.category for link in report.links}
    assert categories == {
        "guide.md": "relative", "nope.md": "relative",
        "https://example.com": "external", "#deep-dive": "anchor",
        "#nope": "anchor", "mailto:a@b.c": "mailto",
        "tel:+123": "other_scheme",
        "//cdn.example.com/x": "external"}
    summary = report.summary
    assert summary["total"] == summary["links"] == 8
    assert summary["files"] == 2
    assert summary["files_with_links"] == 1
    assert summary["relative"] == 2
    assert summary["external_http"] == 2
    assert summary["anchor_only"] == 2
    assert summary["mailto"] == 1
    assert summary["other_scheme"] == 1
    assert summary["broken"] == 1
    assert summary["broken-anchor"] == 1
    assert summary["issues"] == 2
    assert report.any_issues and report.any_broken
    gone = next(link for link in report.links
                if link.target == "nope.md")
    assert gone.exists is False and gone.status == "broken"
    assert [issue.kind for issue in gone.issues] == ["broken_relative"]
    assert all(isinstance(issue, LinkIssue) for issue in gone.issues)
    guide = report.links[0]
    assert guide.exists is True and guide.status == "ok"
    assert guide.source == "SKILL.md" and guide.column == 1


def test_cross_file_anchor_and_duplicate_headings(tmp_path):
    d = make_skill(
        tmp_path,
        body="[a](guide.md#setup-1) [b](guide.md#setup-2) "
             "[c](guide.md#) [d](guide.md#setup?x=1)\n",
        files={"guide.md": "# Setup\n\n# Setup\n"})
    links = check_links(d).links
    assert [link.kind for link in links] == [
        "anchor", "broken-anchor", "broken-anchor", "broken-anchor"]
    assert [link.status for link in links] == [
        "ok", "broken_anchor", "empty", "broken_anchor"]
    assert [link.category for link in links] == ["relative"] * 4
    assert links[2].issues[0].kind == "empty_anchor"


def test_relative_targets_decoded_query_and_fragment_stripped(tmp_path):
    d = make_skill(tmp_path, body=(
        "[spaced](my%20file.md) [angle](<other file.md> \"A title\") "
        "[query](guide.md?plain=1) [frag](guide.md#guide) "
        "[dir](examples/) [up](../beta/SKILL.md) [self](?page=2)\n"),
        files={"my file.md": "# Mine\n", "other file.md": "# Other\n",
               "guide.md": "# Guide\n", "examples/note.md": "# Note\n"})
    make_skill(tmp_path, "beta")
    report = build_links(d)
    assert [link.status for link in report.links] == ["ok"] * 7
    assert report.links[1].title == "A title"
    assert report.links[1].target == "other file.md"
    assert report.summary["issues"] == 0


def test_code_frontmatter_comments_escapes_and_footnotes_skipped(
        tmp_path):
    d = make_skill(tmp_path, body=(
        "```\n[fake](nope.md)\n```\n\n"
        "`[also](nope.md)` <!-- [hidden](nope.md) --> "
        "\\[escaped](nope.md) [note][^1] [real](guide.md)\n\n"
        "[^1]: a footnote, not a link definition\n"),
        files={"guide.md": "# G\n"})
    links = check_links(d).links
    assert [link.target for link in links] == ["guide.md"]
    # A link in frontmatter is metadata, not prose.
    (d / "SKILL.md").write_text(
        "---\nname: alpha\ndescription: see [x](nope.md)\n---\n\n"
        "# alpha\n", encoding="utf-8")
    assert check_links(d).links == []


def test_reference_links_definitions_and_images(tmp_path):
    d = make_skill(tmp_path, body=(
        "![pic](img.png) [ref][g] [collapsed][] [shortcut] "
        "[missing][nope] ![lost][gone]\n\n"
        "[g]: guide.md \"Guide title\"\n"
        "[collapsed]: guide.md\n"
        "[shortcut]: guide.md\n"
        "[unused]: guide.md\n"
        "[g]: other.md\n"),
        files={"guide.md": "# G\n", "img.png": b"\x89PNG"})
    report = check_links(d)
    assert report.summary["images"] == 2
    assert report.summary["reference"] == 5
    assert report.summary["reference_definitions"] == 5
    assert report.summary["unused_references"] == 1
    by_text = {link.text: link for link in report.links}
    assert by_text["ref"].target == "guide.md"  # first definition wins
    assert by_text["ref"].title == "Guide title"
    assert by_text["collapsed"].reference == "collapsed"
    assert by_text["shortcut"].status == "ok"
    assert by_text["missing"].category == "unresolved"
    assert by_text["missing"].issues[0].kind == "unresolved_reference"
    assert by_text["lost"].image is True
    assert by_text["lost"].status == "unresolved"
    file = report.files[0]
    assert isinstance(file, LinksFile)
    assert all(isinstance(ref, LinkReference)
               for ref in file.references)
    uses = {ref.label: ref.uses for ref in file.references
            if not ref.duplicate}
    assert uses == {"g": 1, "collapsed": 1, "shortcut": 1,
                    "unused": 0}
    assert [ref.duplicate for ref in file.references] == [
        False, False, False, False, True]
    assert [issue.kind for issue in file.issues] == [
        "duplicate_reference"]
    assert "reference [g]: guide.md" in render_links(report)


def test_reference_definition_title_on_next_line_and_empty_angle():
    file = extract_links(
        "[a][g] [b][empty]\n\n[g]: guide.md\n    \"Next line\"\n"
        "[empty]: <>\n", source="a.md")
    assert file.links[0].target == "guide.md"
    assert file.links[0].title == "Next line"
    assert file.links[0].status == "unchecked"  # bare text, no base_dir
    assert file.links[1].category == "empty"
    assert file.links[1].issues[0].kind == "empty_destination"


def test_autolinks_and_html_links():
    file = extract_links(
        "<https://example.com/a> <mailto:me@example.com> "
        "<me@example.com> <ftp://example.com/f> "
        '<a href="guide.md" title="Guide">guide</a> '
        "<a href='https://example.com'>web</a> "
        '<a name="here"></a> [jump](#here) <not-a-link>\n',
        source="a.md")
    assert [(link.style, link.category, link.target)
            for link in file.links] == [
        ("autolink", "external", "https://example.com/a"),
        ("autolink", "mailto", "mailto:me@example.com"),
        ("autolink", "mailto", "mailto:me@example.com"),
        ("autolink", "other_scheme", "ftp://example.com/f"),
        ("html", "relative", "guide.md"),
        ("html", "external", "https://example.com"),
        ("inline", "anchor", "#here")]
    assert file.links[2].text == "me@example.com"
    assert file.links[4].title == "Guide"
    assert file.links[4].status == "unchecked"
    assert file.links[6].status == "ok"  # explicit HTML anchor counts


def test_empty_and_malformed_destinations():
    file = extract_links(
        "[a]() [b](<>) [c](#) [d](mailto:) [e](https://) "
        "[f](tel:) [g](/docs/guide.md) [h](data:text/plain,hi)\n")
    assert [link.category for link in file.links] == [
        "empty", "empty", "anchor", "mailto", "external",
        "other_scheme", "absolute", "other_scheme"]
    assert [link.status for link in file.links] == [
        "empty", "empty", "empty", "empty", "broken", "empty",
        "unchecked", "ok"]
    kinds = [issue.kind for link in file.links for issue in link.issues]
    assert kinds == ["empty_destination", "empty_destination",
                      "empty_anchor", "empty_destination",
                      "invalid_target", "empty_destination"]
    # A site-root path is listed unchecked, never a defect here.
    assert file.links[6].exists is None
    assert file.links[6].issues == []


def test_nested_badge_image_and_shortcut_image():
    file = extract_links(
        "[![badge](badge.png)](https://example.com) ![logo]\n\n"
        "[logo]: logo.png\n")
    assert [(link.text, link.target, link.image, link.column)
            for link in file.links] == [
        ("badge", "badge.png", True, 2),
        ("![badge](badge.png)", "https://example.com", False, 1),
        ("logo", "logo.png", True, 44)]


def test_extract_links_bare_text_checks_same_file_anchors():
    file = extract_links(
        "## Workflow\n\n[ok](#workflow) [bad](#workflo) "
        "[rel](guide.md#workflow)\n", source="a.md")
    assert [link.status for link in file.links] == [
        "ok", "broken_anchor", "unchecked"]
    assert file.links[2].exists is None


def test_single_file_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha", "[x](../beta/SKILL.md)\n")
    make_skill(tmp_path, "beta")
    report = check_links(tmp_path)
    assert report.kind == "library"
    assert report.links[0].kind == "internal"
    assert report.links[0].source == "alpha/SKILL.md"
    single = build_links(tmp_path / "alpha" / "SKILL.md")
    assert single.kind == "file"
    assert single.files[0].path == "SKILL.md"
    assert single.links[0].status == "ok"
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        check_links(empty)
    with pytest.raises(SkillpackError):
        check_links(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("[x](y.md)\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_links(plain)


def test_symlinks_not_followed_and_symlinked_target_flagged(tmp_path):
    d = make_skill(tmp_path, "alpha",
                   "[linked](linked.md) [real](guide.md)\n",
                   files={"guide.md": "# G\n"})
    outside = tmp_path / "outside.md"
    outside.write_text("[x](gone.md)\n", encoding="utf-8")
    try:
        (d / "linked.md").symlink_to(outside)
        (d / "alias").symlink_to(d, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    report = check_links(d)
    # The symlinked file/folder are not scanned...
    assert {link.source for link in report.links} == {"SKILL.md"}
    # ...and linking through the symlink is a defect, not a read.
    linked = report.links[0]
    assert linked.status == "symlinked"
    assert linked.exists is None
    assert linked.issues[0].kind == "symlinked_target"
    assert report.links[1].status == "ok"
    with pytest.raises(SkillpackError):
        build_links(d / "linked.md")


def test_unreadable_file_is_an_error_not_a_stop(tmp_path):
    d = make_skill(tmp_path, body="[web](https://example.com)\n",
                   files={"bad.md": b"\xff\xfe not utf-8"})
    report = build_links(d)
    assert report.summary["errors"] == 1
    assert report.summary["total"] == 1
    bad = next(file for file in report.files if file.path == "bad.md")
    assert bad.error and "could not read" in bad.error
    assert "could not be read" in render_links(report)
    assert main(["links", str(d)]) == 1
    assert main(["links", str(d), "--strict"]) == 1


def test_cli_exit_codes_and_json(tmp_path, capsys):
    d = make_skill(tmp_path, body="[web](https://example.com)\n")
    assert main(["links", str(d)]) == 0
    # External links alone never fail --strict; defects do.
    assert main(["links", str(d), "--strict"]) == 0
    capsys.readouterr()
    assert main(["links", str(d), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert set(data) == {"path", "kind", "summary", "files", "links"}
    assert data["kind"] == "skill"
    assert data["summary"]["external_http"] == 1
    assert data["summary"]["external"] == 1
    assert data["files"][0]["links"][0]["category"] == "external"
    assert data["links"][0]["target"] == "https://example.com"
    (d / "SKILL.md").write_text(
        (d / "SKILL.md").read_text(encoding="utf-8")
        + "\n[gone](nope.md)\n", encoding="utf-8")
    # Like its sibling commands: defects are reported, --strict fails.
    assert main(["links", str(d)]) == 0
    assert "MISS" in capsys.readouterr().out
    assert main(["links", str(d), "--strict"]) == 1
    assert "MISS" in render_links(check_links(d))


def test_cli_output_writes_atomically(tmp_path, capsys):
    d = make_skill(tmp_path, body="[web](https://example.com)\n")
    out = tmp_path / "reports" / "links.txt"
    assert main(["links", str(d), "-o", str(out)]) == 0
    assert "links: 1 link(s) in 1 file(s)" in capsys.readouterr().out
    assert "https://example.com" in out.read_text(encoding="utf-8")
    json_out = tmp_path / "links.json"
    assert main(["links", str(d), "--json", "-o", str(json_out)]) == 0
    capsys.readouterr()
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert data["summary"]["total"] == 1
    # An existing file keeps its permissions through the rewrite.
    os.chmod(json_out, 0o640)
    write_links(build_links(d), json_out)
    assert stat.S_IMODE(json_out.stat().st_mode) == 0o640


def test_write_links_refuses_source_and_symlink(tmp_path, capsys):
    d = make_skill(tmp_path, body="[web](https://example.com)\n")
    report = build_links(d)
    with pytest.raises(SkillpackError, match="scanned source"):
        write_links(report, d / "SKILL.md")
    with pytest.raises(SkillpackError, match="scanned source"):
        write_links(report, d / "sub" / ".." / "SKILL.md")
    single = build_links(d / "SKILL.md")
    with pytest.raises(SkillpackError, match="scanned source"):
        write_links(single, d / "SKILL.md")
    assert main(["links", str(d), "-o", str(d / "SKILL.md")]) == 1
    assert "refusing to overwrite" in capsys.readouterr().err
    target = tmp_path / "elsewhere.txt"
    target.write_text("keep me\n", encoding="utf-8")
    link = tmp_path / "report-link.txt"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError, match="symlink"):
        write_links(report, link)
    assert target.read_text(encoding="utf-8") == "keep me\n"


def test_completion_picks_up_links_output_flag():
    for shell in ("bash", "zsh", "fish"):
        script = generate_completion(shell, build_parser())
        assert "links" in script
    assert "--output" in generate_completion("bash", build_parser())
