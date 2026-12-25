import json
import os
import stat

import pytest

from skillpack import (CodeBlock, SkillpackError, build_codeblocks,
                       extract_codeblocks, render_codeblocks,
                       write_codeblocks)
from skillpack.cli import main


def make_skill(root, name="alpha", body=""):
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: A test skill. Use when testing.\n"
        f"---\n\n# {name}\n\n{body}\n", encoding="utf-8")
    return d


def test_basic_block_fields_and_counts():
    blocks = extract_codeblocks(
        "# Title\n\n```python\nx = 1\nprint(x)\n```\n\ntext\n",
        source="SKILL.md")
    assert len(blocks) == 1
    block = blocks[0]
    assert isinstance(block, CodeBlock)
    assert (block.source, block.start_line, block.end_line) == \
        ("SKILL.md", 3, 6)
    assert block.language == "python" and block.info == "python"
    assert block.content == "x = 1\nprint(x)\n"
    assert block.lines == 2
    assert block.bytes == len("x = 1\nprint(x)\n".encode("utf-8"))
    assert block.closed is True
    assert block.to_dict()["content"] == block.content


def test_info_string_language_is_first_word_and_bytes_are_utf8():
    blocks = extract_codeblocks("```Python title=demo\ncafé\n```\n")
    assert blocks[0].language == "Python"
    assert blocks[0].info == "Python title=demo"
    assert blocks[0].bytes == len("café\n".encode("utf-8")) == 6


def test_unlabeled_empty_and_tilde_blocks():
    blocks = extract_codeblocks("```\n```\n\n~~~sh\necho hi\n~~~\n")
    assert [(b.language, b.lines, b.bytes) for b in blocks] == \
        [("", 0, 0), ("sh", 1, 8)]
    assert blocks[0].content == ""


def test_lang_filter_case_insensitive_and_unlabeled():
    text = "```python\na\n```\n```\nb\n```\n```bash\nc\n```\n"
    assert [b.content for b in extract_codeblocks(text, lang="PYTHON")] \
        == ["a\n"]
    assert [b.content for b in extract_codeblocks(text, lang="")] \
        == ["b\n"]
    assert extract_codeblocks(text, lang="rust") == []
    with pytest.raises(SkillpackError):
        extract_codeblocks(text, lang=3)


def test_nested_longer_fence_and_shorter_close_does_not_close():
    blocks = extract_codeblocks(
        "````markdown\n```python\nx\n```\n````\n")
    assert len(blocks) == 1
    assert blocks[0].content == "```python\nx\n```\n"
    assert blocks[0].end_line == 5


def test_closing_fence_needs_same_char_and_no_info():
    blocks = extract_codeblocks(
        "```python\na\n~~~\nb\n``` not-a-close\nc\n```\n")
    assert len(blocks) == 1
    assert blocks[0].content == "a\n~~~\nb\n``` not-a-close\nc\n"


def test_backtick_info_with_backtick_is_not_a_fence():
    assert extract_codeblocks("```a`b\nnot code\n") == []
    # Tilde fences may carry backticks in the info string.
    blocks = extract_codeblocks("~~~a`b\ncode\n~~~\n")
    assert blocks[0].language == "a`b"


def test_unclosed_block_runs_to_eof_and_is_flagged():
    blocks = extract_codeblocks("text\n\n```js\none\ntwo")
    assert len(blocks) == 1
    assert blocks[0].closed is False
    assert blocks[0].end_line == 5
    assert blocks[0].content == "one\ntwo\n"


def test_frontmatter_skipped_and_indent_stripped():
    blocks = extract_codeblocks(
        "---\nname: x\n---\n\n  ```python\n  x = 1\n y = 2\n  ```\n")
    assert len(blocks) == 1
    assert blocks[0].start_line == 5
    assert blocks[0].content == "x = 1\ny = 2\n"
    # Four spaces of indent is an indented block, not a fence.
    assert extract_codeblocks("    ```python\n    x\n") == []


def test_skill_library_and_single_file(tmp_path):
    alpha = make_skill(tmp_path, "alpha", "```python\na\n```")
    (alpha / "guide.md").write_text("```bash\nb\n```\n", encoding="utf-8")
    make_skill(tmp_path, "beta", "```python\nc\n```\n```\nd\n```")

    skill = build_codeblocks(alpha)
    assert skill.kind == "skill"
    assert [f.path for f in skill.files] == ["SKILL.md", "guide.md"]
    assert skill.summary["blocks"] == 2
    assert skill.summary["languages"] == {"bash": 1, "python": 1}

    library = build_codeblocks(tmp_path)
    assert library.kind == "library"
    assert library.summary["files"] == 3
    assert library.summary["blocks"] == 4
    assert library.summary["languages"] == \
        {"": 1, "bash": 1, "python": 2}
    assert [b.source for b in library.blocks] == [
        "alpha/SKILL.md", "alpha/guide.md",
        "beta/SKILL.md", "beta/SKILL.md"]
    assert build_codeblocks(tmp_path, lang="python").summary["blocks"] == 2

    single = build_codeblocks(alpha / "guide.md")
    assert single.kind == "file"
    assert single.files[0].path == "guide.md"
    assert single.blocks[0].source == "guide.md"
    assert single.to_dict()["lang"] is None


def test_symlinks_caches_and_bad_utf8(tmp_path):
    alpha = make_skill(tmp_path, "alpha", "```python\na\n```")
    cache = alpha / "__pycache__"
    cache.mkdir()
    (cache / "cached.md").write_text("```python\nno\n```\n",
                                     encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("```python\nno\n```\n", encoding="utf-8")
    try:
        os.symlink(outside, alpha / "linked.md")
        os.symlink(alpha, tmp_path / "linked-skill")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    (alpha / "broken.md").write_bytes(b"```python\n\xff\xfe\n```\n")

    report = build_codeblocks(alpha)
    assert [f.path for f in report.files] == ["SKILL.md", "broken.md"]
    assert report.summary["blocks"] == 1
    assert report.summary["errors"] == 1
    assert "could not read" in report.files[1].error
    with pytest.raises(SkillpackError, match="symlink"):
        build_codeblocks(tmp_path / "linked-skill")
    with pytest.raises(SkillpackError, match="symlink"):
        build_codeblocks(alpha / "linked.md")


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError, match="no such"):
        build_codeblocks(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("```python\nx\n```\n", encoding="utf-8")
    with pytest.raises(SkillpackError, match="not a Markdown"):
        build_codeblocks(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError, match="no SKILL.md"):
        build_codeblocks(empty)
    with pytest.raises(SkillpackError):
        build_codeblocks(empty, lang=object())


def test_render_text_refences_embedded_fences(tmp_path):
    alpha = make_skill(tmp_path, "alpha",
                       "````markdown\n```python\nx\n```\n````\n\n"
                       "```\nplain\n")
    text = render_codeblocks(build_codeblocks(alpha))
    assert "(skill): 1 file(s), 2 code block(s)" in text
    assert "markdown, 3 line(s)" in text
    assert "  ````markdown" in text  # longer than the embedded fence
    assert "(no language)" in text and "unclosed" in text


def test_cli_text_json_lang_and_exit_codes(tmp_path, capsys):
    alpha = make_skill(tmp_path, "alpha",
                       "```python\na\n```\n```bash\nb\n```")
    assert main(["codeblocks", str(alpha)]) == 0
    out = capsys.readouterr().out
    assert "2 code block(s)" in out and "```python" in out

    assert main(["codeblocks", str(alpha), "--lang", "Python",
                 "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["kind"] == "skill" and data["lang"] == "Python"
    assert data["summary"]["blocks"] == 1
    assert data["files"][0]["blocks"][0]["content"] == "a\n"

    (alpha / "broken.md").write_bytes(b"\xff\xfe")
    assert main(["codeblocks", str(alpha)]) == 1
    assert "could not be read" in capsys.readouterr().out
    assert main(["codeblocks", str(tmp_path / "missing")]) == 1
    assert "error:" in capsys.readouterr().err


def test_cli_output_writes_atomically_and_json(tmp_path, capsys):
    alpha = make_skill(tmp_path, "alpha", "```python\na\n```")
    out_file = tmp_path / "deep" / "blocks.txt"
    assert main(["codeblocks", str(alpha), "-o", str(out_file)]) == 0
    assert "1 code block(s)" in capsys.readouterr().out
    assert "  ```python\n  a\n  ```" in out_file.read_text(encoding="utf-8")
    assert not list(out_file.parent.glob("*.tmp"))

    json_file = tmp_path / "blocks.json"
    assert main(["codeblocks", str(alpha), "--json",
                 "-o", str(json_file)]) == 0
    capsys.readouterr()
    assert json.loads(json_file.read_text(encoding="utf-8"))[
        "summary"]["blocks"] == 1


def test_write_codeblocks_preserves_mode_and_refuses_symlink(tmp_path):
    alpha = make_skill(tmp_path, "alpha", "```python\na\n```")
    report = build_codeblocks(alpha)
    destination = tmp_path / "out.txt"
    destination.write_text("old\n", encoding="utf-8")
    os.chmod(destination, 0o640)
    assert write_codeblocks(report, destination) == destination
    assert stat.S_IMODE(destination.stat().st_mode) == 0o640
    assert "old" not in destination.read_text(encoding="utf-8")

    target = tmp_path / "target.txt"
    target.write_text("keep\n", encoding="utf-8")
    try:
        os.symlink(target, tmp_path / "link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError, match="symlink"):
        write_codeblocks(report, tmp_path / "link.txt")
    assert target.read_text(encoding="utf-8") == "keep\n"
