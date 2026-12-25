import json

import pytest

from skillpack import SkillpackError, check_links, render_links
from skillpack.cli import main


def make_skill(root, name="alpha", body=""):
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: A test skill. Use when testing.\n"
        f"---\n\n# {name}\n\n{body}\n", encoding="utf-8")
    return d


def test_internal_broken_external_anchor(tmp_path):
    d = make_skill(tmp_path, body=(
        "## Deep Dive\n\n"
        "[guide](guide.md) [gone](nope.md) [web](https://example.com) "
        "[jump](#deep-dive) [bad](#nope) [mail](mailto:a@b.c)\n"))
    (d / "guide.md").write_text("# Guide\n", encoding="utf-8")
    report = check_links(d)
    kinds = {l.target: l.kind for l in report.links}
    assert kinds == {"guide.md": "internal", "nope.md": "broken",
                     "https://example.com": "external",
                     "#deep-dive": "anchor", "#nope": "broken-anchor",
                     "mailto:a@b.c": "external"}
    assert report.summary["total"] == 6
    assert report.kind == "skill"


def test_cross_file_anchor_and_duplicate_headings(tmp_path):
    d = make_skill(tmp_path, body="[a](guide.md#setup-1) [b](guide.md#setup-2)\n")
    (d / "guide.md").write_text("# Setup\n\n# Setup\n", encoding="utf-8")
    kinds = [l.kind for l in check_links(d).links]
    assert kinds == ["anchor", "broken-anchor"]


def test_code_fence_and_span_skipped(tmp_path):
    d = make_skill(tmp_path, body=(
        "```\n[fake](nope.md)\n```\n\n`[also](nope.md)` [real](guide.md)\n"))
    (d / "guide.md").write_text("# G\n", encoding="utf-8")
    links = check_links(d).links
    assert [l.target for l in links] == ["guide.md"]


def test_reference_links_and_images(tmp_path):
    d = make_skill(tmp_path, body=(
        "![pic](img.png) [ref][g] [shortcut]\n\n"
        "[g]: guide.md\n[shortcut]: guide.md\n"))
    (d / "guide.md").write_text("# G\n", encoding="utf-8")
    (d / "img.png").write_bytes(b"\x89PNG")
    report = check_links(d)
    assert report.summary["images"] == 1
    assert report.summary["internal"] == 3


def test_library_and_empty_library(tmp_path):
    make_skill(tmp_path, "alpha", "[x](../beta/SKILL.md)\n")
    make_skill(tmp_path, "beta")
    report = check_links(tmp_path)
    assert report.kind == "library"
    assert report.links[0].kind == "internal"
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        check_links(empty)
    with pytest.raises(SkillpackError):
        check_links(tmp_path / "missing")


def test_symlink_not_followed(tmp_path):
    d = make_skill(tmp_path, "alpha")
    outside = tmp_path / "outside.md"
    outside.write_text("[x](gone.md)\n", encoding="utf-8")
    try:
        (d / "linked.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    assert check_links(d).links == []


def test_cli_exit_codes_and_json(tmp_path, capsys):
    d = make_skill(tmp_path, body="[web](https://example.com)\n")
    assert main(["links", str(d)]) == 0
    assert main(["links", str(d), "--strict"]) == 1
    assert main(["links", str(d), "--json"]) == 0
    data = json.loads(capsys.readouterr().out.split("}\n", 1)[-1]
                      if False else capsys.readouterr().out or "{}") \
        if False else None
    # re-run json cleanly
    capsys.readouterr()
    assert main(["links", str(d), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["external"] == 1
    (d / "SKILL.md").write_text(
        (d / "SKILL.md").read_text() + "\n[gone](nope.md)\n")
    assert main(["links", str(d)]) == 1
    assert "MISS" in render_links(check_links(d))
