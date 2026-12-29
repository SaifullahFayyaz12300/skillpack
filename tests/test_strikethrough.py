"""Tests for ``skillpack strikethrough`` span checking (0.57.0)."""

import json
import os

import pytest

from skillpack import (STRIKETHROUGH_KINDS, SkillpackError,
                       StrikethroughReport, StrikethroughSpan,
                       build_strikethrough, check_strikethrough,
                       generate_completion, render_strikethrough,
                       write_strikethrough)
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


def test_double_spans_inventoried():
    file = check_strikethrough(
        "Use ~~old way~~ now.\nAnd ~~older still~~ too.\n",
        source="a.md")
    assert [(s.marker, s.kind, s.text) for s in file.spans] == [
        ("~~", "double", "old way"),
        ("~~", "double", "older still"),
    ]
    assert all(isinstance(s, StrikethroughSpan)
               for s in file.spans)
    assert file.spans[0].source == "a.md"
    assert file.spans[0].line == 1
    assert file.spans[0].end_line == 1
    assert file.spans[0].column == 5
    assert file.spans[0].words == 2
    assert not file.spans[0].empty
    assert file.issues == []
    assert STRIKETHROUGH_KINDS == ("single", "double", "longer")


def test_multiline_and_nested_and_intraword_spans():
    file = check_strikethrough(
        "~~line one\nline two~~ and un~~struck~~done\n"
        "~~outer ~~inner~~ outer~~\n")
    assert [(s.line, s.end_line, s.text) for s in file.spans] == [
        (1, 2, "line one line two"),
        (2, 2, "struck"),
        (3, 3, "outer inner outer"),
        (3, 3, "inner"),
    ]
    assert file.issues == []


def test_nested_markup_plain_text():
    file = check_strikethrough(
        "~~**bold old** and [link old](https://e.com/x) "
        "and `cmd --flag`~~\n")
    assert [s.text for s in file.spans] == [
        "bold old and link old and cmd --flag"]
    assert file.issues == []


def test_code_only_span_is_not_empty():
    file = check_strikethrough("run ~~`old --flag`~~ instead\n")
    assert [s.text for s in file.spans] == ["old --flag"]
    assert file.issues == []


def test_unbalanced_opener_and_stray_closer():
    opener = check_strikethrough("~~never closes here\n")
    assert opener.spans == []
    assert kinds(opener) == ["unbalanced_strikethrough"]
    assert "never closes" in opener.issues[0].message
    closer = check_strikethrough("stray closer here~~ done\n")
    assert closer.spans == []
    assert kinds(closer) == ["unbalanced_strikethrough"]
    assert "closes nothing" in closer.issues[0].message


def test_lone_spaced_marker_is_unbalanced():
    file = check_strikethrough("word ~~ word\n")
    assert file.spans == []
    assert kinds(file) == ["unbalanced_strikethrough"]


def test_empty_spans():
    file = check_strikethrough(
        "a ~~~~ b and ~~ ~~ c and ~~  ~~ d\n")
    assert [(s.marker, s.text, s.empty) for s in file.spans] == [
        ("~~~~", "", True), ("~~", "", True), ("~~", "", True)]
    assert kinds(file) == ["empty_strikethrough"] * 3
    assert "'~~~~'" in file.issues[0].message
    assert "'~~ ~~'" in file.issues[1].message


def test_empty_markup_only_span():
    file = check_strikethrough("a ~~**~~ b\n")
    assert [s.text for s in file.spans] == [""]
    assert kinds(file) == ["empty_strikethrough"]


def test_span_crossing_blank_line():
    file = check_strikethrough("~~old\n\nway~~\n")
    assert [(s.line, s.end_line, s.text) for s in file.spans] == [
        (1, 3, "old way")]
    assert kinds(file) == ["strikethrough_spans_blank_line"]
    assert file.issues[0].line == 1


def test_span_crossing_quoted_blank_line():
    file = check_strikethrough("> ~~old\n>\n> way~~\n")
    assert [s.text for s in file.spans] == ["old way"]
    assert kinds(file) == ["strikethrough_spans_blank_line"]


def test_spaced_markers():
    file = check_strikethrough(
        "~~ old~~ and ~~old ~~ and ~~ old ~~ end\n")
    assert [s.text for s in file.spans] == ["old"] * 3
    assert kinds(file) == ["spaced_strikethrough"] * 3
    assert "hug the text" in file.issues[0].message
    assert "'~~old~~'" in file.issues[0].message


def test_spaced_multiline_span():
    file = check_strikethrough("~~ spaced\nspan ~~\n")
    assert [s.text for s in file.spans] == ["spaced span"]
    assert kinds(file) == ["spaced_strikethrough"]


def test_overlong_marker_runs():
    file = check_strikethrough(
        "a ~~~old~~~ b and ~~old~~~ c and ~~~old~~ d\n")
    assert [(s.marker, s.kind, s.text) for s in file.spans] == [
        ("~~~", "longer", "old"),
        ("~~", "double", "old"),
        ("~~", "double", "old"),
    ]
    # Both runs of ~~~old~~~, plus the long side of each
    # mismatched pair.
    assert kinds(file) == ["overlong_strikethrough_marker"] * 4
    assert "longer than '~~'" in file.issues[0].message


def test_single_tilde_pairs_flagged():
    file = check_strikethrough(
        "~old way~ and ~older~. (~paren~), \"~quoted~\"\n")
    assert [(s.marker, s.kind, s.text) for s in file.spans] == [
        ("~", "single", "old way"),
        ("~", "single", "older"),
        ("~", "single", "paren"),
        ("~", "single", "quoted"),
    ]
    assert kinds(file) == ["single_tilde_strikethrough"] * 4
    assert "not portable" in file.issues[0].message
    assert "'~~old way~~'" in file.issues[0].message


def test_ordinary_tildes_are_clean():
    file = check_strikethrough(
        "about ~10s, over ~50%, ~5 to ~10, range 5~10, "
        "home ~/bin, H~2~O, a ~ b, x ~= y, a ~> b\n")
    assert file.spans == []
    assert file.issues == []


def test_single_tilde_needs_a_hugging_pair():
    # Intraword, hyphen-joined, and tilde-interrupted singles
    # are not read as strikethrough.
    file = check_strikethrough(
        "~old~new and new~old~ and ~old~-style and "
        "~old ~5 items~ done\n")
    assert file.spans == []
    assert file.issues == []


def test_single_tilde_inside_double_span_not_double_counted():
    file = check_strikethrough("~~a ~b~ c~~\n")
    assert [(s.marker, s.text) for s in file.spans] == [
        ("~~", "a b c")]
    assert file.issues == []


def test_single_tilde_in_table_cell():
    file = check_strikethrough(
        "| ~~old~~ | ~cell~ |\n| ~a | b~ |\n")
    assert [(s.marker, s.text) for s in file.spans] == [
        ("~~", "old"), ("~", "cell")]
    assert kinds(file) == ["single_tilde_strikethrough"]


def test_fenced_code_and_frontmatter_skipped():
    text = ("---\nname: x\ndescription: has ~~old~~\n---\n\n"
            "```bash\necho ~~old~~\n```\n\n"
            "~~~\n~~also fenced~~\n~~~\n\nplain ~~real~~ text.\n")
    file = check_strikethrough(text)
    assert [s.text for s in file.spans] == ["real"]
    assert file.issues == []


def test_inline_code_skipped():
    file = check_strikethrough(
        "write `~~old~~` or ``~older~`` not ~~real~~\n"
        "`code\n~~inside code~~\nmore` done\n")
    assert [s.text for s in file.spans] == ["real"]
    assert file.issues == []


def test_html_comment_skipped():
    file = check_strikethrough(
        "<!-- ~~old~~ --> text ~~real~~ <!-- unclosed ~~old~~\n")
    assert [s.text for s in file.spans] == ["real"]
    assert file.issues == []


def test_comment_shown_as_code_is_text():
    file = check_strikethrough(
        "the `<!-- ~~old~~ -->` marker, and ~~real~~ done.\n")
    assert [s.text for s in file.spans] == ["real"]
    assert file.issues == []


def test_comment_inside_span_dropped_from_text():
    file = check_strikethrough("~~old <!-- note --> way~~\n")
    assert [s.text for s in file.spans] == ["old way"]
    assert file.issues == []


def test_escaped_tildes_are_literal():
    file = check_strikethrough(
        "\\~~old\\~~ and \\~older\\~ but ~~real~~\n")
    assert [s.text for s in file.spans] == ["real"]
    assert file.issues == []


def test_double_backslash_span_counts():
    file = check_strikethrough("a \\\\~~real~~ b\n")
    assert [s.text for s in file.spans] == ["real"]
    assert file.issues == []


def test_urls_skipped_but_link_text_checked():
    file = check_strikethrough(
        "[~~link text~~](https://e.com/~user/~~x~~) "
        "https://e.com/~a~b <https://e.com/~~y~~>\n")
    assert [s.text for s in file.spans] == ["link text"]
    assert file.issues == []


def test_reference_definition_url_skipped_title_checked():
    file = check_strikethrough(
        "[x][r] and ~~real~~\n\n"
        "[r]: https://e.com/~~x~~ \"~~title~~\"\n")
    assert [s.text for s in file.spans] == ["real", "title"]
    assert file.issues == []


def test_html_attribute_url_skipped_title_checked():
    file = check_strikethrough(
        '<a href="https://e.com/~~x~~" title="~~t~~">y</a>\n')
    assert [s.text for s in file.spans] == ["t"]
    assert file.issues == []


def test_no_strikethrough_no_issues():
    file = check_strikethrough("plain prose, nothing special.\n")
    assert file.spans == []
    assert file.issues == []


def test_build_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha", body="~~old way~~\n")
    make_skill(tmp_path, "beta", body="broken ~~old and ~older~\n")
    report = build_strikethrough(tmp_path)
    assert isinstance(report, StrikethroughReport)
    assert report.kind == "library"
    assert report.summary["files"] == 2
    assert report.summary["spans"] == 2
    assert report.summary["double"] == 1
    assert report.summary["single"] == 1
    assert report.summary["unbalanced"] == 1
    assert report.summary["single_tilde"] == 1
    assert report.summary["files_with_issues"] == 1
    assert report.summary["files_without_strikethrough"] == 0
    assert report.any_issues
    one = build_strikethrough(tmp_path / "alpha")
    assert one.kind == "skill"
    assert not one.any_issues


def test_build_single_file(tmp_path):
    doc = tmp_path / "notes.md"
    doc.write_text("~~old~~ and ~older~\n", encoding="utf-8")
    report = build_strikethrough(doc)
    assert report.kind == "file"
    assert report.summary["spans"] == 2
    assert report.files[0].path == "notes.md"


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError):
        build_strikethrough(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("~~old~~\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_strikethrough(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_strikethrough(empty)


def test_symlinked_path_refused(tmp_path):
    make_skill(tmp_path, "alpha", body="~~old~~\n")
    link = tmp_path / "link"
    try:
        link.symlink_to(tmp_path / "alpha", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        build_strikethrough(link)


def test_symlinked_file_inside_skill_skipped(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="~~old~~\n")
    outside = tmp_path / "outside.md"
    outside.write_text("~~broken\n", encoding="utf-8")
    try:
        (skill / "linked.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    report = build_strikethrough(skill)
    assert report.summary["files"] == 1
    assert report.summary["spans"] == 1
    assert not report.any_issues


def test_unreadable_file_is_error_not_fatal(tmp_path):
    make_skill(tmp_path, "alpha", body="~~old~~\n",
               files={"bad.md": b"\xff\xfe ~~old~~"})
    report = build_strikethrough(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["spans"] == 1


def test_render_and_json_shape(tmp_path):
    make_skill(tmp_path, "alpha", body="~~old~~ and ~older~\n")
    report = build_strikethrough(tmp_path / "alpha")
    text = render_strikethrough(report)
    assert "1 double" in text
    assert "1 single" in text
    assert "[single tilde]" in text
    data = report.to_dict()
    assert set(data) == {"path", "kind", "summary", "files"}
    span = data["files"][0]["spans"][0]
    assert span["marker"] == "~~"
    assert span["kind"] == "double"
    assert span["text"] == "old"
    assert span["words"] == 1
    assert span["empty"] is False
    assert json.dumps(data)


def test_write_atomic_and_refusals(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="~~old~~\n")
    report = build_strikethrough(skill)
    out = tmp_path / "deep" / "report.txt"
    assert write_strikethrough(report, out) == out
    assert "1 span(s)" in out.read_text(encoding="utf-8")
    out_json = tmp_path / "report.json"
    write_strikethrough(report, out_json, as_json=True)
    assert json.loads(out_json.read_text(encoding="utf-8"))[
        "summary"]["spans"] == 1
    with pytest.raises(SkillpackError):
        write_strikethrough(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(out)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        write_strikethrough(report, link)


def test_write_keeps_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="~~old~~\n")
    out = tmp_path / "report.txt"
    out.write_text("old\n", encoding="utf-8")
    os.chmod(out, 0o640)
    write_strikethrough(build_strikethrough(skill), out)
    assert oct(out.stat().st_mode & 0o777) == "0o640"


def test_cli_exit_codes(tmp_path, capsys):
    make_skill(tmp_path, "alpha", body="~~old~~\n")
    make_skill(tmp_path, "beta", body="broken ~~old\n")
    assert main(["strikethrough", str(tmp_path / "alpha")]) == 0
    assert "1 span(s)" in capsys.readouterr().out
    assert main(["strikethrough", str(tmp_path / "beta")]) == 0
    capsys.readouterr()
    assert main(["strikethrough", str(tmp_path / "beta"),
                 "--strict"]) == 1
    capsys.readouterr()
    assert main(["strikethrough", str(tmp_path / "alpha"),
                 "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["spans"] == 1
    out = tmp_path / "out.txt"
    assert main(["strikethrough", str(tmp_path / "alpha"),
                 "-o", str(out)]) == 0
    assert "->" in capsys.readouterr().out
    assert out.is_file()
    assert main(["strikethrough", str(tmp_path / "missing")]) == 1
    capsys.readouterr()


def test_completion_includes_command():
    from skillpack.cli import build_parser
    for shell in ("bash", "zsh", "fish"):
        assert "strikethrough" in generate_completion(
            shell, build_parser())
