"""Tests for ``skillpack math`` checking (0.59.0)."""

import json
import os

import pytest

from skillpack import (MATH_KINDS, MathReport, MathSpan,
                       SkillpackError, build_math, check_math,
                       generate_completion, render_math,
                       write_math)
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


def test_inline_and_display_inventoried():
    file = check_math(
        "Area $x + y$ now.\n\n$$\nx^2 + y^2\n$$\n",
        source="a.md")
    assert [(s.delimiter, s.text, s.kind) for s in file.spans] == [
        ("$", "x + y", "inline"),
        ("$$", "x^2 + y^2", "display"),
    ]
    assert all(isinstance(s, MathSpan) for s in file.spans)
    assert file.spans[0].source == "a.md"
    assert file.spans[0].line == 1
    assert file.spans[0].column == 6
    assert file.spans[0].end_line == 1
    assert file.spans[0].chars == 5
    assert not file.spans[0].empty
    assert file.spans[1].line == 3
    assert file.spans[1].end_line == 5
    assert file.issues == []
    assert MATH_KINDS == ("inline", "display", "longer")


def test_display_on_one_line_and_padded():
    file = check_math("$$x^2$$ and $$ x + y $$ done\n")
    assert [s.text for s in file.spans] == ["x^2", "x + y"]
    assert [s.kind for s in file.spans] == ["display"] * 2
    assert file.issues == []


def test_display_may_cross_blank_lines():
    file = check_math("$$\n\nx + y\n\n$$\n")
    assert [s.text for s in file.spans] == ["x + y"]
    assert file.issues == []


def test_single_dollar_inside_display_is_content():
    file = check_math("$$a $ b$$ and $c$\n")
    assert [(s.delimiter, s.text) for s in file.spans] == [
        ("$$", "a $ b"), ("$", "c")]
    assert file.issues == []


def test_inline_may_wrap_inside_paragraph():
    file = check_math("formula $x +\ny$ wraps\n")
    assert [s.text for s in file.spans] == ["x + y"]
    assert file.spans[0].end_line == 2
    assert file.issues == []


def test_unbalanced_display_flagged():
    file = check_math("before $$x + y\nstill going\n")
    assert file.spans == []
    assert kinds(file) == ["unbalanced_math"]
    assert file.issues[0].line == 1
    assert "unbalanced '$$' never closes" \
        in file.issues[0].message
    assert "closing '$$'" in file.issues[0].message


def test_unbalanced_inline_expression_flagged():
    file = check_math("formula $x + y never closes\n")
    assert file.spans == []
    assert kinds(file) == ["unbalanced_math"]
    assert "unbalanced '$' never closes" \
        in file.issues[0].message


def test_unbalanced_inline_before_display_flagged():
    file = check_math("$x + $$y$$ done\n")
    assert [(s.delimiter, s.text) for s in file.spans] == [
        ("$$", "y")]
    assert kinds(file) == ["unbalanced_math"]


def test_stray_closer_flagged():
    file = check_math("formula x + y$ done\n")
    assert file.spans == []
    assert kinds(file) == ["unbalanced_math"]
    assert "closes nothing" in file.issues[0].message


def test_empty_math_flagged():
    file = check_math("a $$$$ b $$ $$ c $ $ d\n$$\n$$\n")
    assert [(s.delimiter, s.text, s.empty)
            for s in file.spans] == [
        ("$$$$", "", True), ("$$", "", True),
        ("$", "", True), ("$$", "", True)]
    assert kinds(file) == ["empty_math"] * 4
    assert "nothing inside it" in file.issues[0].message


def test_inline_spanning_blank_line_flagged():
    file = check_math("formula $x +\n\ny$ end\n")
    assert [s.text for s in file.spans] == ["x + y"]
    assert kinds(file) == ["math_spans_blank_line"]
    assert "spans a blank line" in file.issues[0].message
    assert "display math" in file.issues[0].message


def test_spaced_inline_flagged():
    file = check_math(
        "$ x + y$ and $x + y $ and $ x + y $\n")
    assert [s.text for s in file.spans] == ["x + y"] * 3
    assert kinds(file) == ["spaced_math"] * 3
    assert "space just inside" in file.issues[0].message
    assert "'$x + y$'" in file.issues[0].message


def test_spaced_single_word_flagged():
    file = check_math("$alpha $ and $ x$\n")
    assert [s.text for s in file.spans] == ["alpha", "x"]
    assert kinds(file) == ["spaced_math"] * 2


def test_overlong_delimiter_flagged():
    file = check_math("$$$x$$$ and $$y$$$\n")
    assert [(s.delimiter, s.kind) for s in file.spans] == [
        ("$$$", "longer"), ("$$$", "longer")]
    # Both runs of the first span, the closing run of the
    # second: three overlong delimiters in all.
    assert kinds(file) == ["overlong_math_delimiter"] * 3
    assert "longer than '$$'" in file.issues[0].message


def test_currency_amounts_are_not_math():
    file = check_math(
        "costs $5 and $10, range $5-$10, from $5 to $10, "
        "lone $5.00, $1,000, $5k, $5 million, tax $0.50\n")
    assert file.spans == []
    assert file.issues == []


def test_currency_beside_math():
    file = check_math(
        "budget $5 and $x^2$ works, costs $5, formula $y$ "
        "due, tax $0.50\n")
    assert [s.text for s in file.spans] == ["x^2", "y"]
    assert file.issues == []


def test_tight_digit_led_span_is_math():
    file = check_math("$5$ and $2x + 1$ and $3.14$\n")
    assert [s.text for s in file.spans] == ["5", "2x + 1", "3.14"]
    assert file.issues == []


def test_spaced_digit_led_expression_is_spaced_math():
    file = check_math("sum $ 2 + 2 $ done\n")
    assert [s.text for s in file.spans] == ["2 + 2"]
    assert kinds(file) == ["spaced_math"]


def test_closing_dollar_before_digit_never_closes():
    # The $10 is the next amount, so the first dollar is
    # currency and only the tight pair after it is math.
    file = check_math("$5 and $10 and $x$\n")
    assert [s.text for s in file.spans] == ["x"]
    assert file.issues == []


def test_variable_mentions_are_not_math():
    file = check_math(
        "set $HOME and $PATH, $name and $other, $HOME/bin, "
        "${HOME} and ${PATH}, $(command) and $(other)\n")
    assert file.spans == []
    assert file.issues == []


def test_lone_dollar_sign_and_suffix_amount_clean():
    file = check_math("the $ sign, written 5$ in some places\n")
    assert file.spans == []
    assert file.issues == []


def test_commands_and_text_inside_math():
    file = check_math(
        r"$\frac{a}{b}$ and $\sin x$ and "
        r"$\text{hello world} + x$ and $alpha + beta$" "\n")
    assert len(file.spans) == 4
    assert file.issues == []


def test_escaped_dollars_ignored():
    file = check_math(
        "price \\$5 and \\$10, formula $x \\$ y$ done\n")
    assert [s.text for s in file.spans] == ["x \\$ y"]
    assert file.issues == []


def test_fenced_code_and_frontmatter_skipped():
    text = ("---\nname: x\ndescription: $x$ and $$y$$\n"
            "---\n\n```text\n$x$ $$y$$\n```\n\n"
            "plain $z$ text.\n")
    file = check_math(text)
    assert [s.text for s in file.spans] == ["z"]
    assert file.issues == []


def test_inline_code_skipped():
    file = check_math(
        "write `$x$` or `$$y$$` not $z$\n")
    assert [s.text for s in file.spans] == ["z"]
    assert file.issues == []


def test_html_comment_skipped():
    file = check_math(
        "<!-- $x$ $$y$$ --> text $z$ <!-- unclosed $w$\n")
    assert [s.text for s in file.spans] == ["z"]
    assert file.issues == []


def test_comment_shown_as_code_is_text():
    file = check_math(
        "the `<!-- $x$ -->` marker, and $y$ done.\n")
    assert [s.text for s in file.spans] == ["y"]
    assert file.issues == []


def test_link_text_checked_destination_skipped():
    file = check_math(
        "[$x$](https://example.com/$y$) and "
        "https://example.com/$z$ bare\n\n"
        "[r]: https://example.com/$w$\n")
    assert [s.text for s in file.spans] == ["x"]
    assert file.issues == []


def test_blockquoted_display_math():
    file = check_math("> $$x\n> + y$$\n> $a + b$\n")
    assert [(s.delimiter, s.text) for s in file.spans] == [
        ("$$", "x + y"), ("$", "a + b")]
    assert file.issues == []


def test_no_math_no_issues():
    file = check_math("plain prose, nothing special.\n")
    assert file.spans == []
    assert file.issues == []


def test_build_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha", body="$x + y$ and $$z^2$$\n")
    make_skill(tmp_path, "beta", body="empty $$$$ and $5\n")
    report = build_math(tmp_path)
    assert isinstance(report, MathReport)
    assert report.kind == "library"
    assert report.summary["files"] == 2
    assert report.summary["spans"] == 3
    assert report.summary["inline"] == 1
    assert report.summary["display"] == 1
    assert report.summary["longer"] == 1
    assert report.summary["empty"] == 1
    assert report.summary["files_with_issues"] == 1
    assert report.summary["files_without_math"] == 0
    assert report.any_issues
    one = build_math(tmp_path / "alpha")
    assert one.kind == "skill"
    assert not one.any_issues


def test_build_single_file(tmp_path):
    doc = tmp_path / "notes.md"
    doc.write_text("$x + y$\n", encoding="utf-8")
    report = build_math(doc)
    assert report.kind == "file"
    assert report.summary["spans"] == 1
    assert report.files[0].path == "notes.md"


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError):
        build_math(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("$x$\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_math(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_math(empty)


def test_symlinked_path_refused(tmp_path):
    make_skill(tmp_path, "alpha", body="$x$\n")
    link = tmp_path / "link"
    try:
        link.symlink_to(tmp_path / "alpha", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        build_math(link)


def test_symlinked_file_inside_skill_skipped(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="$x$\n")
    outside = tmp_path / "outside.md"
    outside.write_text("$$y$$\n", encoding="utf-8")
    try:
        (skill / "linked.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    report = build_math(skill)
    assert report.summary["files"] == 1
    assert report.summary["spans"] == 1
    assert not report.any_issues


def test_unreadable_file_is_error_not_fatal(tmp_path):
    make_skill(tmp_path, "alpha", body="$x$\n",
               files={"bad.md": b"\xff\xfe $y$"})
    report = build_math(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["spans"] == 1


def test_render_and_json_shape(tmp_path):
    make_skill(tmp_path, "alpha", body="$x + y$ and $$$$\n")
    report = build_math(tmp_path / "alpha")
    text = render_math(report)
    assert "1 inline" in text
    assert "1 longer" in text
    assert "[empty]" in text
    data = report.to_dict()
    assert set(data) == {"path", "kind", "summary", "files"}
    span = data["files"][0]["spans"][0]
    assert span["text"] == "x + y"
    assert span["kind"] == "inline"
    assert span["delimiter"] == "$"
    assert span["empty"] is False
    assert json.dumps(data)


def test_write_atomic_and_refusals(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="$x$\n")
    report = build_math(skill)
    out = tmp_path / "deep" / "report.txt"
    assert write_math(report, out) == out
    assert "1 span(s)" in out.read_text(encoding="utf-8")
    out_json = tmp_path / "report.json"
    write_math(report, out_json, as_json=True)
    assert json.loads(out_json.read_text(encoding="utf-8"))[
        "summary"]["spans"] == 1
    with pytest.raises(SkillpackError):
        write_math(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(out)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        write_math(report, link)


def test_write_keeps_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="$x$\n")
    out = tmp_path / "report.txt"
    out.write_text("old\n", encoding="utf-8")
    os.chmod(out, 0o640)
    write_math(build_math(skill), out)
    assert oct(out.stat().st_mode & 0o777) == "0o640"


def test_cli_exit_codes(tmp_path, capsys):
    make_skill(tmp_path, "alpha", body="$x + y$\n")
    make_skill(tmp_path, "beta", body="empty $$$$\n")
    assert main(["math", str(tmp_path / "alpha")]) == 0
    assert "1 span(s)" in capsys.readouterr().out
    assert main(["math", str(tmp_path / "beta")]) == 0
    capsys.readouterr()
    assert main(["math", str(tmp_path / "beta"),
                 "--strict"]) == 1
    capsys.readouterr()
    assert main(["math", str(tmp_path / "alpha"),
                 "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["spans"] == 1
    out = tmp_path / "out.txt"
    assert main(["math", str(tmp_path / "alpha"),
                 "-o", str(out)]) == 0
    assert "->" in capsys.readouterr().out
    assert out.is_file()
    assert main(["math", str(tmp_path / "missing")]) == 1
    capsys.readouterr()


def test_completion_includes_command():
    from skillpack.cli import build_parser
    for shell in ("bash", "zsh", "fish"):
        assert "math" in generate_completion(
            shell, build_parser())
