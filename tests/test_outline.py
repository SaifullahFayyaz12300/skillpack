import json

import pytest

from skillpack import (DEFAULT_OUTLINE_MAX_DEPTH, SkillpackError,
                       build_outline, parse_outline, render_outline)
from skillpack.cli import main


def make_skill(root, name="alpha", body=""):
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: A test skill. Use when testing.\n"
        f"---\n\n# {name}\n\n{body}\n", encoding="utf-8")
    return d


def test_tree_anchors_and_own_vs_total_words():
    doc = parse_outline(
        "intro words here\n"
        "\n"
        "# Title\n"
        "\n"
        "one two\n"
        "\n"
        "## Workflow\n"
        "\n"
        "three four five\n"
        "\n"
        "### Step one\n"
        "\n"
        "six\n"
        "\n"
        "## Rules\n"
        "\n"
        "seven eight\n")
    assert doc.preamble_words == 3
    assert doc.total_words == 11
    assert doc.heading_count == 4
    (title,) = doc.sections
    assert (title.level, title.text, title.anchor, title.line) == \
        (1, "Title", "title", 3)
    assert title.words == 2
    assert title.total_words == 8
    assert title.end_line == 17
    workflow, rules = title.children
    assert workflow.words == 3
    assert workflow.total_words == 4
    assert workflow.end_line == 14
    (step,) = workflow.children
    assert (step.level, step.words, step.total_words) == (3, 1, 1)
    assert (rules.words, rules.total_words) == (2, 2)
    assert doc.listed_sections == 4


def test_duplicate_anchors_and_inline_formatting():
    doc = parse_outline(
        "# What's **new**?\n\n## Setup\n\n## `Setup`\n\n## Setup\n")
    title = doc.sections[0]
    assert title.text == "What's new?"
    assert title.anchor == "whats-new"
    assert [s.anchor for s in title.children] == \
        ["setup", "setup-1", "setup-2"]


def test_frontmatter_fences_and_code_words_excluded():
    doc = parse_outline(
        "---\nname: alpha\ndescription: not counted words\n---\n"
        "# Alpha\n"
        "\n"
        "real words\n"
        "\n"
        "```markdown\n"
        "# Not a heading\n"
        "code words ignored\n"
        "```\n"
        "\n"
        "~~~\n"
        "## Also not a heading\n"
        "~~~\n"
        "\n"
        "## After\n"
        "\n"
        "tail\n")
    assert doc.heading_count == 2
    assert doc.preamble_words == 0
    alpha = doc.sections[0]
    assert alpha.words == 2
    assert alpha.total_words == 3
    assert alpha.children[0].text == "After"


def test_unclosed_fence_swallows_the_rest():
    doc = parse_outline("# A\n\none\n\n```\n## Hidden\nwords\n")
    assert doc.heading_count == 1
    assert doc.total_words == 1


def test_setext_headings():
    doc = parse_outline(
        "Big Title\n"
        "=========\n"
        "\n"
        "one\n"
        "\n"
        "Smaller\n"
        "-------\n"
        "\n"
        "two three\n"
        "\n"
        "---\n"  # after a blank line: a rule, not a heading
        "\n"
        "four\n")
    (title,) = doc.sections
    assert (title.level, title.text, title.anchor) == (1, "Big Title",
                                                       "big-title")
    (smaller,) = title.children
    assert (smaller.level, smaller.text) == (2, "Smaller")
    assert smaller.words == 3  # "two three" + "four"
    assert doc.total_words == 4


def test_word_counting_links_comments_and_punctuation():
    doc = parse_outline(
        "# A\n\n"
        "See [the guide](guide.md) and ![a diagram](img.png). "
        "<!-- hidden note --> | --- |\n"
        "[ref]: https://example.com/not-counted\n")
    assert doc.sections[0].words == 6  # See the guide and a diagram


def test_max_depth_prunes_listing_but_not_totals():
    text = ("# A\n\none\n\n## B\n\ntwo\n\n### C\n\nthree four\n\n"
            "## C\n\nfive\n")
    doc = parse_outline(text, max_depth=2)
    (a,) = doc.sections
    b, second_c = a.children
    assert b.children == []  # ### C hidden
    assert b.total_words == 3  # two + three four still roll up
    assert a.total_words == 5
    assert doc.heading_count == 4
    assert doc.listed_sections == 3
    # Anchors still number the hidden heading, as GitHub does.
    assert second_c.anchor == "c-1"
    assert DEFAULT_OUTLINE_MAX_DEPTH == 6
    for bad in (0, 7, -1, True, "2"):
        with pytest.raises(SkillpackError):
            parse_outline(text, max_depth=bad)


def test_skipped_levels_nest_under_nearest_shallower():
    doc = parse_outline("### Deep first\n\none\n\n# Top\n\ntwo\n")
    deep, top = doc.sections
    assert deep.level == 3
    assert top.children == []


def test_no_headings_file(tmp_path):
    target = tmp_path / "notes.md"
    target.write_text("just some words\nmore words\n", encoding="utf-8")
    report = build_outline(target)
    assert report.kind == "file"
    (file,) = report.files
    assert file.path == "notes.md"
    assert file.sections == []
    assert file.preamble_words == file.total_words == 5
    assert "(no headings)" in render_outline(report)
    assert report.summary == {"files": 1, "sections": 0, "headings": 0,
                              "words": 5, "errors": 0}


def test_single_file_and_bad_paths(tmp_path):
    target = tmp_path / "guide.markdown"
    target.write_text("# Guide\n\none\n", encoding="utf-8")
    assert build_outline(target).files[0].sections[0].anchor == "guide"
    plain = tmp_path / "data.txt"
    plain.write_text("# Nope\n", encoding="utf-8")
    with pytest.raises(SkillpackError, match="not a Markdown file"):
        build_outline(plain)
    with pytest.raises(SkillpackError, match="no such file"):
        build_outline(tmp_path / "missing.md")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError, match="no skill folders"):
        build_outline(empty)


def test_skill_folder_all_markdown_caches_excluded(tmp_path):
    d = make_skill(tmp_path, body="## Workflow\n\none two\n")
    (d / "guide.md").write_text("# Guide\n\nthree\n", encoding="utf-8")
    refs = d / "references"
    refs.mkdir()
    (refs / "deep.md").write_text("# Deep\n\nfour\n", encoding="utf-8")
    cache = d / "__pycache__"
    cache.mkdir()
    (cache / "junk.md").write_text("# Junk\n", encoding="utf-8")
    (d / "notes.txt").write_text("# Not markdown\n", encoding="utf-8")
    report = build_outline(d)
    assert report.kind == "skill"
    assert [f.path for f in report.files] == \
        ["SKILL.md", "guide.md", "references/deep.md"]
    assert report.summary["files"] == 3
    assert report.summary["errors"] == 0
    skill = report.files[0]
    assert [s.text for s in skill.sections[0].children] == ["Workflow"]


def test_library_outlines_every_skill(tmp_path):
    make_skill(tmp_path, "alpha", "## A\n\none\n")
    make_skill(tmp_path, "beta", "## B\n\ntwo\n")
    (tmp_path / "README.md").write_text("# Library\n", encoding="utf-8")
    report = build_outline(tmp_path)
    assert report.kind == "library"
    assert [f.path for f in report.files] == \
        ["README.md", "alpha/SKILL.md", "beta/SKILL.md"]


def test_symlinks_never_followed(tmp_path):
    d = make_skill(tmp_path, "alpha")
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\n", encoding="utf-8")
    try:
        (d / "linked.md").symlink_to(outside)
        (d / "linked-dir").symlink_to(tmp_path, target_is_directory=True)
        link = tmp_path / "link.md"
        link.symlink_to(outside)
        dir_link = tmp_path / "dir-link"
        dir_link.symlink_to(d, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    report = build_outline(d)
    assert [f.path for f in report.files] == ["SKILL.md"]
    with pytest.raises(SkillpackError, match="symlink"):
        build_outline(link)
    with pytest.raises(SkillpackError, match="symlink"):
        build_outline(dir_link)


def test_unreadable_file_reported_not_fatal(tmp_path):
    d = make_skill(tmp_path, body="one\n")
    (d / "broken.md").write_bytes(b"# Broken \xff\xfe\n")
    report = build_outline(d)
    assert report.summary["errors"] == 1
    broken = [f for f in report.files if f.path == "broken.md"][0]
    assert broken.error and "could not read" in broken.error
    assert report.files[0].error is None
    assert "error:" in render_outline(report)


def test_cli_exit_codes_and_json(tmp_path, capsys):
    d = make_skill(tmp_path, body="## Workflow\n\none two\n")
    assert main(["outline", str(d)]) == 0
    out = capsys.readouterr().out
    assert "# alpha (#alpha)" in out
    assert "## Workflow (#workflow) — 2 own / 2 total" in out
    assert main(["outline", str(d), "--max-depth", "1", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["kind"] == "skill"
    assert data["max_depth"] == 1
    assert data["summary"]["headings"] == 2
    assert data["summary"]["sections"] == 1
    (section,) = data["files"][0]["sections"]
    assert section["children"] == []
    assert section["total_words"] == 2
    assert main(["outline", str(tmp_path / "missing")]) == 1
    assert "error:" in capsys.readouterr().err
    assert main(["outline", str(d), "--max-depth", "0"]) == 1
    capsys.readouterr()
    (d / "broken.md").write_bytes(b"\xff\xfe")
    assert main(["outline", str(d)]) == 1
    capsys.readouterr()
    single = d / "SKILL.md"
    assert main(["outline", str(single)]) == 0
    assert "(file)" in capsys.readouterr().out
