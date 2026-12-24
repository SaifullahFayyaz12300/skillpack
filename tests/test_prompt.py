"""Tests for ``skillpack prompt`` paste-ready rendering (0.38.0).

One skill folder or a whole library flattened into a single
Markdown prompt: frontmatter summary, instruction body verbatim,
supporting text files inlined in fenced blocks sorted by path.
Hidden files, symlinks, binary files, and oversized files are
listed as omitted, never inlined; --no-files lists names only;
--max-file-bytes, -o, --json, broken frontmatter, per-skill
errors, completion from the parser.
"""

import json
import os

import pytest

from skillpack import (DEFAULT_PROMPT_MAX_FILE_BYTES, SUPPORTED_SHELLS,
                       SkillpackError, build_prompt,
                       generate_completion, render_skill_prompt)
from skillpack.cli import main

SKILL = ("---\n"
         "name: alpha\n"
         "description: Use when demoing things well.\n"
         "version: 1.2.0\n"
         "author: Ada\n"
         "tags: [demo, test]\n"
         "---\n"
         "\n"
         "# Alpha\n"
         "\n"
         "Do the thing carefully.\n")


def write(folder, text=SKILL):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    return folder


def test_single_skill_prompt_shape(tmp_path):
    folder = write(tmp_path / "alpha")
    report = build_prompt(folder)
    assert report.kind == "skill"
    skill = report.skills[0]
    assert skill.status == "ok"
    assert skill.name == "alpha"
    assert skill.version == "1.2.0"
    assert skill.tags == ["demo", "test"]
    assert skill.markdown == (
        "# Skill: alpha\n"
        "\n"
        "> Use when demoing things well.\n"
        "\n"
        "Version: 1.2.0 · Author: Ada · Tags: demo, test\n"
        "\n"
        "# Alpha\n"
        "\n"
        "Do the thing carefully.\n")
    assert report.markdown == skill.markdown
    assert report.summary["skills"] == 1
    assert report.summary["errors"] == 0
    assert report.summary["characters"] == len(skill.markdown)


def test_supporting_files_inlined_sorted_with_language(tmp_path):
    folder = write(tmp_path / "alpha")
    (folder / "examples").mkdir()
    (folder / "examples" / "timing.csv").write_text(
        "start,end\n0,1\n", encoding="utf-8")
    (folder / "notes.md").write_text("Remember this.\n", encoding="utf-8")
    skill = render_skill_prompt(folder)
    assert [f.path for f in skill.files] == [
        "examples/timing.csv", "notes.md"]
    assert all(f.status == "included" for f in skill.files)
    assert "## Supporting files\n" in skill.markdown
    assert "### `examples/timing.csv`\n\n```csv\nstart,end\n0,1\n```\n" \
        in skill.markdown
    assert "### `notes.md`\n\n```md\nRemember this.\n```\n" \
        in skill.markdown


def test_fence_longer_than_backtick_runs_inside(tmp_path):
    folder = write(tmp_path / "alpha")
    (folder / "template.md").write_text(
        "Use:\n\n```\ncode\n```\n\nand ````four```` ticks.\n",
        encoding="utf-8")
    skill = render_skill_prompt(folder)
    assert "`````md\n" in skill.markdown
    assert skill.markdown.rstrip().endswith("`````")


def test_no_files_lists_names_only(tmp_path):
    folder = write(tmp_path / "alpha")
    (folder / "data.txt").write_text("secret-ish content\n",
                                     encoding="utf-8")
    report = build_prompt(folder, include_files=False)
    skill = report.skills[0]
    assert skill.files[0].status == "listed"
    assert "- `data.txt` (19 bytes)\n" in skill.markdown
    assert "secret-ish content" not in skill.markdown
    assert report.summary["files_included"] == 0


def test_hidden_binary_and_oversized_omitted_not_inlined(tmp_path):
    folder = write(tmp_path / "alpha")
    (folder / ".env").write_text("TOKEN=hunter2\n", encoding="utf-8")
    (folder / "logo.png").write_bytes(b"\x89PNG\x00\x01\x02")
    (folder / "big.txt").write_text("x" * 100, encoding="utf-8")
    skill = render_skill_prompt(folder, max_file_bytes=10)
    by_path = {f.path: f for f in skill.files}
    assert by_path[".env"].status == "omitted"
    assert by_path[".env"].reason == "hidden file"
    assert by_path["logo.png"].reason == "binary file"
    assert "larger than --max-file-bytes" in by_path["big.txt"].reason
    assert "hunter2" not in skill.markdown
    assert "x" * 100 not in skill.markdown
    assert "_Not included: hidden file (14 bytes)._" in skill.markdown
    assert skill.omitted == 3


def test_symlinked_file_and_folder_not_followed(tmp_path):
    folder = write(tmp_path / "alpha")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside content\n", encoding="utf-8")
    try:
        os.symlink(outside, folder / "link.txt")
        os.symlink(tmp_path, folder / "linkdir")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    skill = render_skill_prompt(folder)
    by_path = {f.path: f for f in skill.files}
    assert by_path["link.txt"].reason == "symlink"
    assert by_path["linkdir"].reason == "symlinked folder"
    assert "outside content" not in skill.markdown


def test_caches_and_pyc_dropped_entirely(tmp_path):
    folder = write(tmp_path / "alpha")
    cache = folder / "__pycache__"
    cache.mkdir()
    (cache / "mod.pyc").write_bytes(b"\x00")
    (folder / "mod.pyc").write_bytes(b"\x00")
    (folder / ".DS_Store").write_bytes(b"\x00")
    skill = render_skill_prompt(folder)
    assert skill.files == []
    assert "Supporting files" not in skill.markdown


def test_broken_frontmatter_renders_whole_file_with_note(tmp_path):
    folder = write(tmp_path / "alpha",
                   text="# No frontmatter\n\nJust instructions.\n")
    skill = render_skill_prompt(folder)
    assert skill.status == "ok"
    assert skill.name == "alpha"
    assert skill.frontmatter_error
    assert "frontmatter could not be parsed" in skill.markdown
    assert "Just instructions." in skill.markdown


def test_empty_body_and_crlf_normalised(tmp_path):
    folder = tmp_path / "alpha"
    folder.mkdir()
    (folder / "SKILL.md").write_bytes(
        b"---\r\nname: alpha\r\ndescription: Use when testing.\r\n"
        b"---\r\n")
    skill = render_skill_prompt(folder)
    assert "\r" not in skill.markdown
    assert "has no instruction body" in skill.markdown


def test_library_sorted_and_separated(tmp_path):
    write(tmp_path / "lib" / "beta",
          SKILL.replace("alpha", "beta").replace("Alpha", "Beta"))
    write(tmp_path / "lib" / "alpha")
    (tmp_path / "lib" / "not-a-skill").mkdir()
    report = build_prompt(tmp_path / "lib")
    assert report.kind == "library"
    assert [s.name for s in report.skills] == ["alpha", "beta"]
    assert "\n---\n\n# Skill: beta\n" in report.markdown


def test_unreadable_skill_is_error_but_library_continues(tmp_path):
    write(tmp_path / "lib" / "alpha")
    bad = tmp_path / "lib" / "bad"
    bad.mkdir(parents=True)
    (bad / "SKILL.md").write_bytes(b"\xff\xfe not utf-8")
    report = build_prompt(tmp_path / "lib")
    assert report.summary["ok"] == 1
    assert report.summary["errors"] == 1
    assert "# Skill: alpha" in report.markdown


def test_bad_path_and_bad_limit_raise(tmp_path):
    with pytest.raises(SkillpackError):
        build_prompt(tmp_path / "missing")
    with pytest.raises(SkillpackError):
        build_prompt(tmp_path)  # no skills inside
    folder = write(tmp_path / "alpha")
    with pytest.raises(SkillpackError):
        build_prompt(folder, max_file_bytes=-1)
    with pytest.raises(SkillpackError):
        build_prompt(folder, max_file_bytes=True)


def test_max_file_bytes_boundary(tmp_path):
    folder = write(tmp_path / "alpha")
    (folder / "exact.txt").write_text("12345", encoding="utf-8")
    skill = render_skill_prompt(folder, max_file_bytes=5)
    assert skill.files[0].status == "included"
    skill = render_skill_prompt(folder, max_file_bytes=4)
    assert skill.files[0].status == "omitted"
    assert DEFAULT_PROMPT_MAX_FILE_BYTES == 65536


def test_cli_stdout_is_paste_clean(tmp_path, capsys):
    folder = write(tmp_path / "alpha")
    assert main(["prompt", str(folder)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Skill: alpha\n")
    assert "prompt:" not in out


def test_cli_json_and_output_file(tmp_path, capsys):
    folder = write(tmp_path / "alpha")
    (folder / "data.txt").write_text("hello\n", encoding="utf-8")
    assert main(["prompt", str(folder), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["kind"] == "skill"
    assert data["summary"]["files_included"] == 1
    assert data["skills"][0]["files"][0]["path"] == "data.txt"
    assert "# Skill: alpha" in data["markdown"]

    destination = tmp_path / "out" / "prompt.md"
    assert main(["prompt", str(folder), "-o", str(destination)]) == 0
    assert destination.read_text(encoding="utf-8").startswith(
        "# Skill: alpha\n")
    assert "1 skill(s)" in capsys.readouterr().out


def test_cli_error_exit_code_and_stderr(tmp_path, capsys):
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "SKILL.md").write_bytes(b"\xff\xfe")
    assert main(["prompt", str(bad)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error" in captured.err
    assert main(["prompt", str(tmp_path / "missing")]) == 1
    assert "error:" in capsys.readouterr().err


def test_completion_includes_prompt():
    from skillpack.cli import build_parser
    for shell in SUPPORTED_SHELLS:
        assert "prompt" in generate_completion(shell, build_parser())
