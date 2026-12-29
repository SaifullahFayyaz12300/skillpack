"""Tests for ``skillpack highlights`` checking (0.60.0)."""

import json
import os

import pytest

from skillpack import (HIGHLIGHT_KINDS, HighlightSpan,
                       HighlightsReport, SkillpackError,
                       build_highlights, check_highlights,
                       generate_completion, render_highlights,
                       write_highlights)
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


def test_spans_inventoried():
    file = check_highlights(
        "Mark ==key point== now, and ==this== too.\n",
        source="a.md")
    assert [(s.marker, s.text, s.kind) for s in file.spans] == [
        ("==", "key point", "double"),
        ("==", "this", "double"),
    ]
    assert all(isinstance(s, HighlightSpan) for s in file.spans)
    assert file.spans[0].source == "a.md"
    assert file.spans[0].line == 1
    assert file.spans[0].column == 6
    assert file.spans[0].end_line == 1
    assert file.spans[0].words == 2
    assert not file.spans[0].empty
    assert file.issues == []
    assert HIGHLIGHT_KINDS == ("double", "longer")


def test_nested_and_intraword_spans():
    file = check_highlights(
        "==outer ==inner== outer== un==marked==done\n")
    assert [s.text for s in file.spans] == [
        "outer inner outer", "inner", "marked"]
    assert file.issues == []


def test_span_may_wrap_inside_paragraph():
    file = check_highlights("mark ==key\npoint== wraps\n")
    assert [s.text for s in file.spans] == ["key point"]
    assert file.spans[0].end_line == 2
    assert file.issues == []


def test_unbalanced_opener_flagged():
    file = check_highlights("mark ==key point\nstill going\n")
    assert file.spans == []
    assert kinds(file) == ["unbalanced_highlight"]
    assert file.issues[0].line == 1
    assert "unbalanced '==' never closes" \
        in file.issues[0].message
    assert "closing '=='" in file.issues[0].message


def test_stray_closer_flagged():
    file = check_highlights("mark key point== done\n")
    assert file.spans == []
    assert kinds(file) == ["unbalanced_highlight"]
    assert "closes nothing" in file.issues[0].message


def test_empty_highlight_flagged():
    file = check_highlights("a ==== b == == c\n")
    assert [(s.marker, s.text, s.empty) for s in file.spans] == [
        ("====", "", True), ("==", "", True)]
    assert kinds(file) == ["empty_highlight"] * 2
    assert "nothing inside it" in file.issues[0].message


def test_span_crossing_blank_line_flagged():
    file = check_highlights("mark ==key\n\npoint== end\n")
    assert [s.text for s in file.spans] == ["key point"]
    assert kinds(file) == ["highlight_spans_blank_line"]
    assert "spans a blank line" in file.issues[0].message


def test_empty_span_crossing_blank_line_flagged():
    file = check_highlights("==\n\n==\n")
    assert [s.text for s in file.spans] == [""]
    assert kinds(file) == ["empty_highlight",
                           "highlight_spans_blank_line"]


def test_spaced_markers_flagged():
    file = check_highlights(
        "== key== and ==key == and == key ==\n")
    assert [s.text for s in file.spans] == ["key"] * 3
    assert kinds(file) == ["spaced_highlight"] * 3
    assert "space against its text" in file.issues[0].message
    assert "'==key=='" in file.issues[0].message


def test_overlong_marker_flagged():
    file = check_highlights("===key=== and ==key===\n")
    assert [(s.marker, s.kind) for s in file.spans] == [
        ("===", "longer"), ("==", "double")]
    # Both runs of the first span, the closing run of the
    # second: three overlong markers in all.
    assert kinds(file) == ["overlong_highlight_marker"] * 3
    assert "longer than '=='" in file.issues[0].message


def test_overlong_empty_and_unbalanced_flagged():
    file = check_highlights("a ===== b\n\n===key\n")
    assert [(s.marker, s.empty) for s in file.spans] == [
        ("=====", True)]
    assert kinds(file) == ["empty_highlight",
                           "overlong_highlight_marker",
                           "overlong_highlight_marker",
                           "unbalanced_highlight"]


def test_single_equals_left_alone():
    file = check_highlights(
        "x = 1, a = b, count=3, a == b is a comparison, "
        "strict a === b, not a !== b, arrow a ==> b\n")
    assert file.spans == []
    assert file.issues == []


def test_setext_heading_underline_left_alone():
    file = check_highlights(
        "Title\n=====\n\n> Quoted title\n> ===\n\n"
        "text ==key== here\n")
    assert [s.text for s in file.spans] == ["key"]
    assert file.issues == []


def test_equals_line_after_blank_can_open():
    file = check_highlights("intro\n\n==\nkey==\n")
    assert [s.text for s in file.spans] == ["key"]
    assert kinds(file) == ["spaced_highlight"]


def test_escaped_markers_ignored():
    file = check_highlights(
        "write \\==not marked\\== but ==this== counts\n")
    assert [s.text for s in file.spans] == ["this"]
    assert file.issues == []


def test_fenced_code_and_frontmatter_skipped():
    text = ("---\nname: x\ndescription: ==front==\n"
            "---\n\n```text\n==fenced==\n```\n\n"
            "plain ==body== text.\n")
    file = check_highlights(text)
    assert [s.text for s in file.spans] == ["body"]
    assert file.issues == []


def test_inline_code_skipped():
    file = check_highlights(
        "write `==example==` not ==this==\n")
    assert [s.text for s in file.spans] == ["this"]
    assert file.issues == []


def test_html_comment_skipped():
    file = check_highlights(
        "<!-- ==hidden== --> text ==shown== <!-- open ==x==\n")
    assert [s.text for s in file.spans] == ["shown"]
    assert file.issues == []


def test_comment_shown_as_code_is_text():
    file = check_highlights(
        "the `<!-- ==x== -->` marker, and ==y== done.\n")
    assert [s.text for s in file.spans] == ["y"]
    assert file.issues == []


def test_link_text_checked_destination_skipped():
    file = check_highlights(
        "[==key==](https://example.com/?a==b) and "
        "https://example.com/?x==y bare\n\n"
        "[r]: https://example.com/?z==w\n")
    assert [s.text for s in file.spans] == ["key"]
    assert file.issues == []


def test_code_and_markup_inside_span_kept_as_text():
    file = check_highlights(
        "==a `code` [link](url) **bold**==\n")
    assert [s.text for s in file.spans] == ["a code link bold"]
    assert file.issues == []


def test_blockquoted_highlight():
    file = check_highlights("> ==quoted\n> text==\n")
    assert [s.text for s in file.spans] == ["quoted text"]
    assert file.issues == []


def test_no_highlights_no_issues():
    file = check_highlights("plain prose, nothing special.\n")
    assert file.spans == []
    assert file.issues == []


def test_build_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha", body="==key point==\n")
    make_skill(tmp_path, "beta", body="empty ==== here\n")
    report = build_highlights(tmp_path)
    assert isinstance(report, HighlightsReport)
    assert report.kind == "library"
    assert report.summary["files"] == 2
    assert report.summary["spans"] == 2
    assert report.summary["double"] == 1
    assert report.summary["longer"] == 1
    assert report.summary["empty"] == 1
    assert report.summary["files_with_issues"] == 1
    assert report.summary["files_without_highlights"] == 0
    assert report.any_issues
    one = build_highlights(tmp_path / "alpha")
    assert one.kind == "skill"
    assert not one.any_issues


def test_build_single_file(tmp_path):
    doc = tmp_path / "notes.md"
    doc.write_text("==key==\n", encoding="utf-8")
    report = build_highlights(doc)
    assert report.kind == "file"
    assert report.summary["spans"] == 1
    assert report.files[0].path == "notes.md"


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError):
        build_highlights(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("==key==\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_highlights(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_highlights(empty)


def test_symlinked_path_refused(tmp_path):
    make_skill(tmp_path, "alpha", body="==key==\n")
    link = tmp_path / "link"
    try:
        link.symlink_to(tmp_path / "alpha", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        build_highlights(link)


def test_symlinked_file_inside_skill_skipped(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="==key==\n")
    outside = tmp_path / "outside.md"
    outside.write_text("==outside==\n", encoding="utf-8")
    try:
        (skill / "linked.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    report = build_highlights(skill)
    assert report.summary["files"] == 1
    assert report.summary["spans"] == 1
    assert not report.any_issues


def test_unreadable_file_is_error_not_fatal(tmp_path):
    make_skill(tmp_path, "alpha", body="==key==\n",
               files={"bad.md": b"\xff\xfe ==x=="})
    report = build_highlights(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["spans"] == 1


def test_render_and_json_shape(tmp_path):
    make_skill(tmp_path, "alpha", body="==key point== and ====\n")
    report = build_highlights(tmp_path / "alpha")
    text = render_highlights(report)
    assert "1 double" in text
    assert "1 longer" in text
    assert "[empty]" in text
    data = report.to_dict()
    assert set(data) == {"path", "kind", "summary", "files"}
    span = data["files"][0]["spans"][0]
    assert span["text"] == "key point"
    assert span["kind"] == "double"
    assert span["marker"] == "=="
    assert span["empty"] is False
    assert json.dumps(data)


def test_write_atomic_and_refusals(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="==key==\n")
    report = build_highlights(skill)
    out = tmp_path / "deep" / "report.txt"
    assert write_highlights(report, out) == out
    assert "1 span(s)" in out.read_text(encoding="utf-8")
    out_json = tmp_path / "report.json"
    write_highlights(report, out_json, as_json=True)
    assert json.loads(out_json.read_text(encoding="utf-8"))[
        "summary"]["spans"] == 1
    with pytest.raises(SkillpackError):
        write_highlights(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(out)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        write_highlights(report, link)


def test_write_keeps_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="==key==\n")
    out = tmp_path / "report.txt"
    out.write_text("old\n", encoding="utf-8")
    os.chmod(out, 0o640)
    write_highlights(build_highlights(skill), out)
    assert oct(out.stat().st_mode & 0o777) == "0o640"


def test_cli_exit_codes(tmp_path, capsys):
    make_skill(tmp_path, "alpha", body="==key point==\n")
    make_skill(tmp_path, "beta", body="empty ==== here\n")
    assert main(["highlights", str(tmp_path / "alpha")]) == 0
    assert "1 span(s)" in capsys.readouterr().out
    assert main(["highlights", str(tmp_path / "beta")]) == 0
    capsys.readouterr()
    assert main(["highlights", str(tmp_path / "beta"),
                 "--strict"]) == 1
    capsys.readouterr()
    assert main(["highlights", str(tmp_path / "alpha"),
                 "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["spans"] == 1
    out = tmp_path / "out.txt"
    assert main(["highlights", str(tmp_path / "alpha"),
                 "-o", str(out)]) == 0
    assert "->" in capsys.readouterr().out
    assert out.is_file()
    assert main(["highlights", str(tmp_path / "missing")]) == 1
    capsys.readouterr()


def test_completion_includes_command():
    from skillpack.cli import build_parser
    for shell in ("bash", "zsh", "fish"):
        assert "highlights" in generate_completion(
            shell, build_parser())
