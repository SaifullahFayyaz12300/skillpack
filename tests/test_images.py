"""Tests for ``skillpack images`` Markdown image extraction (0.46.0)."""

import json
import os

import pytest

from skillpack import (ImagesReport, MarkdownImage, SkillpackError,
                       build_images, extract_images,
                       generate_completion, render_images, write_images)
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


def kinds(image):
    return [issue.kind for issue in image.issues]


def test_extract_inline_with_title_and_remote():
    text = ('# T\n\n![Flow diagram](img/flow.png "The flow") and '
             '![Banner](https://example.com/banner.png)\n')
    images = extract_images(text, source="a.md")
    assert len(images) == 2
    first, second = images
    assert isinstance(first, MarkdownImage)
    assert (first.source, first.line, first.style) == ("a.md", 3, "inline")
    assert first.alt == "Flow diagram"
    assert first.src == "img/flow.png" and first.title == "The flow"
    assert first.kind == "local" and first.exists is None
    assert first.issues == []
    assert second.kind == "remote" and second.title is None


def test_angle_destination_single_quote_title_and_parens():
    text = ("![A chart](<my pics/chart (1).png> 'A title')\n"
            "![B](img/b(2).png)\n")
    images = extract_images(text)
    assert images[0].src == "my pics/chart (1).png"
    assert images[0].title == "A title"
    assert images[1].src == "img/b(2).png"


def test_reference_collapsed_shortcut_and_first_definition_wins():
    text = ("![Full][Diagram] ![Collapsed][] ![Shortcut] ![plain]\n\n"
            "[diagram]: img/d.png \"D title\"\n"
            "[collapsed]: img/c.png\n"
            "[shortcut]: img/s.png\n"
            "[diagram]: img/other.png\n")
    images = extract_images(text)
    assert [i.src for i in images] == ["img/d.png", "img/c.png",
                                       "img/s.png"]
    assert images[0].title == "D title"
    assert all(i.style == "reference" for i in images)
    assert images[0].reference == "Diagram"


def test_unresolved_reference_and_duplicate_definition_issue(tmp_path):
    skill = make_skill(tmp_path, body=(
        "![Gone][nope]\n\n[d]: img/d.png\n[d]: img/e.png\n"))
    report = build_images(skill)
    image = report.images[0]
    assert image.kind == "unknown" and image.src == ""
    assert kinds(image) == ["unresolved_reference"]
    assert [(i.line, i.kind) for i in report.files[0].issues] == [
        (11, "duplicate_reference")]
    assert report.any_issues and report.summary["issues"] == 2


def test_html_img_missing_and_empty_alt():
    text = ('<img src="a.png"> <img alt="" src="b.png"> '
            "<img alt='A cat' src='c.png' title='Cat'>\n")
    images = extract_images(text)
    assert [i.style for i in images] == ["html"] * 3
    assert images[0].alt is None and kinds(images[0]) == ["missing_alt"]
    assert kinds(images[1]) == ["empty_alt"]
    assert images[2].alt == "A cat" and images[2].title == "Cat"
    assert images[2].issues == []


def test_empty_generic_and_redundant_alt_flagged():
    text = ("![](a.png)\n![   ](b.png)\n![image](c.png)\n"
            "![flow-diagram](img/flow-diagram.png)\n"
            "![diagram.png](img/diagram.png)\n")
    images = extract_images(text)
    assert [kinds(i) for i in images] == [
        ["empty_alt"], ["empty_alt"], ["generic_alt"],
        ["redundant_alt"], ["redundant_alt"]]


def test_fences_code_spans_comments_frontmatter_escaped_skipped():
    text = ("---\nname: x\ndescription: ![fm](fm.png)\n---\n"
            "![real](real.png)\n"
            "```\n![fenced](f.png)\n```\n"
            "`![span](s.png)` and \\![escaped](e.png)\n"
            "<!-- ![comment](c.png)\n"
            "still comment ![more](m.png) -->\n"
            "![after](after.png)\n")
    images = extract_images(text)
    assert [i.src for i in images] == ["real.png", "after.png"]


def test_nested_brackets_in_alt_and_multiple_per_line():
    text = "![a [nested] label](a.png) ![b](b.png) ![c](c.png)\n"
    images = extract_images(text)
    assert [i.alt for i in images] == ["a [nested] label", "b", "c"]


def test_empty_fragment_and_unsupported_scheme():
    text = ("![a]()\n![b](#section)\n![see chart](ftp://example.com/c.png)\n"
            "![d](//cdn.example.com/d.png)\n"
            "![e](data:image/png;base64,AAAA)\n"
            "![f](data:text/plain,hello)\n")
    images = extract_images(text)
    assert [i.kind for i in images] == [
        "unknown", "unknown", "other", "remote", "data", "data"]
    assert kinds(images[0]) == ["empty_source"]
    assert kinds(images[1]) == ["empty_source"]
    assert kinds(images[2]) == ["unsupported_scheme"]
    assert kinds(images[5]) == ["not_image_data"]


def test_local_checks_exist_broken_folder_and_extension(tmp_path):
    skill = make_skill(
        tmp_path,
        body=("![working diagram](img/ok.png)\n![missing picture](img/gone.png)\n"
              "![a folder](img)\n![the notes](notes.md)\n"
              "![encoded name](img/my%20pic.png?v=2#frag)\n"),
        files={"img/ok.png": b"12345", "img/my pic.png": b"xy",
               "notes.md": "# notes\n"})
    report = build_images(skill)
    by_alt = {i.alt: i for i in report.images}
    assert by_alt["working diagram"].exists is True
    assert by_alt["working diagram"].size_bytes == 5 and by_alt["working diagram"].issues == []
    assert by_alt["missing picture"].exists is False
    assert kinds(by_alt["missing picture"]) == ["broken_local"]
    assert kinds(by_alt["a folder"]) == ["not_a_file"]
    assert kinds(by_alt["the notes"]) == ["not_image_extension"]
    assert by_alt["encoded name"].exists is True
    assert by_alt["encoded name"].size_bytes == 2
    summary = report.summary
    assert summary["local"] == 5 and summary["broken"] == 1
    assert summary["local_bytes"] == 15  # ok.png + notes.md + my pic.png


def test_symlinked_image_and_folder_not_followed(tmp_path):
    skill = make_skill(
        tmp_path,
        body="![linked picture](link.png)\n![via](linked/inside.png)\n",
        files={"real.png": b"data", "elsewhere/inside.png": b"data"})
    os.symlink(skill / "real.png", skill / "link.png")
    os.symlink(skill / "elsewhere", skill / "linked")
    report = build_images(skill)
    assert [kinds(i) for i in report.images] == [
        ["symlinked_image"], ["symlinked_image"]]
    assert all(i.exists is None and i.size_bytes is None
               for i in report.images)


def test_build_skill_library_and_file(tmp_path):
    make_skill(tmp_path, "alpha", body="![a](a.png)\n",
               files={"a.png": b"x", "guide.md": "![g](g.png)\n",
                      "g.png": b"y"})
    make_skill(tmp_path, "beta", body="No pictures.\n")
    report = build_images(tmp_path)
    assert isinstance(report, ImagesReport)
    assert report.kind == "library"
    assert report.summary["images"] == 2
    assert [f.path for f in report.files] == [
        "alpha/SKILL.md", "alpha/guide.md", "beta/SKILL.md"]
    single = build_images(tmp_path / "alpha" / "guide.md")
    assert single.kind == "file" and single.images[0].src == "g.png"
    assert single.images[0].exists is True


def test_unreadable_file_is_error_not_fatal(tmp_path):
    make_skill(tmp_path, body="![a](a.png)\n",
               files={"a.png": b"x", "bad.md": b"\xff\xfe![b](b.png)"})
    report = build_images(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["images"] == 1
    assert "could not read" in report.files[1].error


def test_bad_paths_refused(tmp_path):
    with pytest.raises(SkillpackError, match="no such"):
        build_images(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("![a](a.png)\n", encoding="utf-8")
    with pytest.raises(SkillpackError, match="not a Markdown"):
        build_images(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError, match="no SKILL.md"):
        build_images(empty)


def test_symlinked_path_and_caches_excluded(tmp_path):
    skill = make_skill(tmp_path, body="![a](a.png)\n",
                       files={"a.png": b"x",
                              "__pycache__/cached.md": "![c](c.png)\n"})
    os.symlink(skill / "SKILL.md", skill / "linked.md")
    report = build_images(skill)
    assert [f.path for f in report.files] == ["SKILL.md"]
    link = tmp_path / "link-to-skill"
    os.symlink(skill, link)
    with pytest.raises(SkillpackError, match="symlink"):
        build_images(link)


def test_render_and_summary_counts(tmp_path):
    skill = make_skill(
        tmp_path,
        body="![working diagram](ok.png)\n![](https://example.com/x.png)\n",
        files={"ok.png": b"123"})
    report = build_images(skill)
    text = render_images(report)
    assert "1 file(s), 2 image(s), 1 local, 1 remote, 1 issue(s)" in text
    assert "![working diagram](ok.png) — local, 3 byte(s)" in text
    assert "issue line 9: alt text is empty" in text
    summary = report.summary
    assert summary["missing_alt"] == 1
    assert summary["unique_sources"] == 2
    assert summary["inline"] == 2


def test_cli_text_json_strict_and_output(tmp_path, capsys):
    skill = make_skill(tmp_path, body="![](gone.png)\n")
    assert main(["images", str(skill)]) == 0
    out = capsys.readouterr().out
    assert "1 image(s)" in out and "does not exist" in out
    assert main(["images", str(skill), "--strict"]) == 1
    capsys.readouterr()
    assert main(["images", str(skill), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["kind"] == "skill"
    assert payload["summary"]["broken"] == 1
    assert payload["files"][0]["images"][0]["issues"][0]["kind"] \
        in ("empty_alt", "broken_local")
    destination = tmp_path / "out" / "images.json"
    assert main(["images", str(skill), "--json",
                 "-o", str(destination)]) == 0
    assert "images: 1 image(s)" in capsys.readouterr().out
    assert json.loads(destination.read_text(encoding="utf-8"))[
        "summary"]["images"] == 1


def test_cli_clean_skill_strict_passes(tmp_path, capsys):
    skill = make_skill(tmp_path, body="![A diagram](d.png)\n",
                       files={"d.png": b"x"})
    assert main(["images", str(skill), "--strict"]) == 0
    assert "0 issue(s)" in capsys.readouterr().out


def test_write_images_atomic_and_symlink_refused(tmp_path):
    skill = make_skill(tmp_path, body="![a](a.png)\n",
                       files={"a.png": b"x"})
    report = build_images(skill)
    destination = tmp_path / "report.txt"
    destination.write_text("old\n", encoding="utf-8")
    os.chmod(destination, 0o640)
    assert write_images(report, destination) == destination
    assert "1 image(s)" in destination.read_text(encoding="utf-8")
    assert oct(destination.stat().st_mode & 0o777) == "0o640"
    assert not list(tmp_path.glob(".report.txt.*.tmp"))
    link = tmp_path / "link.txt"
    os.symlink(destination, link)
    with pytest.raises(SkillpackError, match="symlink"):
        write_images(report, link)


def test_completion_covers_images():
    for shell in ("bash", "zsh", "fish"):
        script = generate_completion(shell)
        assert "images" in script and "strict" in script
