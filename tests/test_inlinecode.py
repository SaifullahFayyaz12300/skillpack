"""Tests for ``skillpack inline-code`` span checking (0.55.0)."""

import json
import os

import pytest

from skillpack import (INLINE_CODE_KINDS, InlineCodeReport,
                       InlineCodeSpan, SkillpackError,
                       build_inline_code, check_inline_code,
                       generate_completion, render_inline_code,
                       write_inline_code)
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


def kinds(file):
    return [issue.kind for issue in file.issues]


def test_single_double_and_longer_spans():
    file = check_inline_code(
        "run `make test`, see ``a ` tick``, or ```x `` y```.\n",
        source="a.md")
    assert [(s.ticks, s.kind, s.text) for s in file.spans] == [
        (1, "single", "make test"),
        (2, "double", "a ` tick"),
        (3, "longer", "x `` y"),
    ]
    assert all(isinstance(s, InlineCodeSpan) for s in file.spans)
    assert file.spans[0].source == "a.md"
    assert file.spans[0].column == 5
    assert file.spans[0].chars == 9
    assert not file.spans[0].empty
    assert file.issues == []
    assert INLINE_CODE_KINDS == ("single", "double", "longer")


def test_padded_span_strips_one_space_each_end():
    file = check_inline_code("write `` `code` `` like that.\n")
    assert [s.text for s in file.spans] == ["`code`"]
    assert file.issues == []


def test_span_across_lines_in_one_paragraph():
    file = check_inline_code("run `make\ntest` now.\n")
    assert [(s.line, s.end_line, s.text) for s in file.spans] == [
        (1, 2, "make test")]
    assert file.issues == []


def test_unbalanced_backtick_never_closes():
    file = check_inline_code("run `make test now.\n")
    assert file.spans == []
    assert kinds(file) == ["unbalanced_backtick"]
    assert file.issues[0].line == 1
    assert "never closes" in file.issues[0].message


def test_unbalanced_double_run():
    file = check_inline_code("see ``code` here.\n")
    # The double run has no double closer; the single is text
    # waiting for its own pair, so both are unbalanced.
    assert file.spans == []
    assert kinds(file) == ["unbalanced_backtick",
                           "unbalanced_backtick"]


def test_empty_code_spans():
    file = check_inline_code("a ` ` b and ``  `` c.\n")
    assert [(s.ticks, s.empty) for s in file.spans] == [
        (1, True), (2, True)]
    assert kinds(file) == ["empty_code_span", "empty_code_span"]


def test_span_crossing_blank_line():
    file = check_inline_code("run `make\n\ntest` now.\n")
    assert len(file.spans) == 1
    assert kinds(file) == ["code_span_spans_blank_line"]
    assert file.issues[0].line == 1


def test_fenced_code_and_frontmatter_skipped():
    text = ("---\nname: x\ndescription: has `tick\n---\n\n"
            "```bash\necho `unclosed\n```\n\nplain `ok` text.\n")
    file = check_inline_code(text)
    assert [s.text for s in file.spans] == ["ok"]
    assert file.issues == []


def test_tilde_fence_skipped():
    file = check_inline_code("~~~\n`unclosed\n~~~\n\n`ok`\n")
    assert [s.text for s in file.spans] == ["ok"]
    assert file.issues == []


def test_html_comment_skipped():
    file = check_inline_code("<!-- `unclosed --> text `ok`\n")
    assert [s.text for s in file.spans] == ["ok"]
    assert file.issues == []


def test_escaped_backtick_is_literal():
    file = check_inline_code("a \\`not code\\` b `ok`\n")
    assert [s.text for s in file.spans] == ["ok"]
    assert file.issues == []


def test_no_code_no_issues():
    file = check_inline_code("plain prose, no ticks.\n")
    assert file.spans == []
    assert file.issues == []


def test_build_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha", body="run `make` now.\n")
    make_skill(tmp_path, "beta", body="broken `tick\n")
    report = build_inline_code(tmp_path)
    assert isinstance(report, InlineCodeReport)
    assert report.kind == "library"
    assert report.summary["files"] == 2
    assert report.summary["spans"] == 1
    assert report.summary["single"] == 1
    assert report.summary["unbalanced"] == 1
    assert report.summary["files_with_issues"] == 1
    assert report.any_issues
    one = build_inline_code(tmp_path / "alpha")
    assert one.kind == "skill"
    assert not one.any_issues


def test_build_single_file(tmp_path):
    doc = tmp_path / "notes.md"
    doc.write_text("use `x` and ``y``.\n", encoding="utf-8")
    report = build_inline_code(doc)
    assert report.kind == "file"
    assert report.summary["spans"] == 2
    assert report.files[0].path == "notes.md"


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError):
        build_inline_code(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("`x`\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_inline_code(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_inline_code(empty)


def test_symlinked_path_refused(tmp_path):
    make_skill(tmp_path, "alpha", body="`x`\n")
    link = tmp_path / "link"
    try:
        link.symlink_to(tmp_path / "alpha", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        build_inline_code(link)


def test_unreadable_file_is_error_not_fatal(tmp_path):
    make_skill(tmp_path, "alpha", body="`ok`\n",
               files={"bad.md": b"\xff\xfe `x`"})
    report = build_inline_code(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["spans"] == 1


def test_render_and_json_shape(tmp_path):
    make_skill(tmp_path, "alpha", body="run `make` and ` `\n")
    report = build_inline_code(tmp_path / "alpha")
    text = render_inline_code(report)
    assert "2 single" in text
    assert "[empty]" in text
    data = report.to_dict()
    assert set(data) == {"path", "kind", "summary", "files"}
    span = data["files"][0]["spans"][0]
    assert span["text"] == "make"
    assert span["kind"] == "single"
    assert json.dumps(data)


def test_write_atomic_and_refusals(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="`x`\n")
    report = build_inline_code(skill)
    out = tmp_path / "deep" / "report.txt"
    assert write_inline_code(report, out) == out
    assert "1 span(s)" in out.read_text(encoding="utf-8")
    out_json = tmp_path / "report.json"
    write_inline_code(report, out_json, as_json=True)
    assert json.loads(out_json.read_text(encoding="utf-8"))[
        "summary"]["spans"] == 1
    with pytest.raises(SkillpackError):
        write_inline_code(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(out)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        write_inline_code(report, link)


def test_write_keeps_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="`x`\n")
    out = tmp_path / "report.txt"
    out.write_text("old\n", encoding="utf-8")
    os.chmod(out, 0o640)
    write_inline_code(build_inline_code(skill), out)
    assert oct(out.stat().st_mode & 0o777) == "0o640"


def test_cli_exit_codes(tmp_path, capsys):
    make_skill(tmp_path, "alpha", body="`ok`\n")
    make_skill(tmp_path, "beta", body="broken `tick\n")
    assert main(["inline-code", str(tmp_path / "alpha")]) == 0
    assert "1 span(s)" in capsys.readouterr().out
    assert main(["inline-code", str(tmp_path / "beta")]) == 0
    capsys.readouterr()
    assert main(["inline-code", str(tmp_path / "beta"),
                 "--strict"]) == 1
    capsys.readouterr()
    assert main(["inline-code", str(tmp_path / "alpha"),
                 "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["spans"] == 1
    out = tmp_path / "out.txt"
    assert main(["inline-code", str(tmp_path / "alpha"),
                 "-o", str(out)]) == 0
    assert "->" in capsys.readouterr().out
    assert out.is_file()


def test_completion_includes_command():
    from skillpack.cli import build_parser
    for shell in ("bash", "zsh", "fish"):
        assert "inline-code" in generate_completion(
            shell, build_parser())


def test_comment_shown_as_code_is_text():
    file = check_inline_code(
        "the `<!-- skillpack:toc -->` marker, and "
        "<!-- `hidden` --> done.\n")
    assert [s.text for s in file.spans] == ["<!-- skillpack:toc -->"]
    assert file.issues == []
