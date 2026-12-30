"""Tests for ``skillpack kbd`` checking (0.63.0)."""

import json
import os

import pytest

from skillpack import (KBD_KINDS, KBD_MAX_TEXT_LENGTH, KbdReport,
                       KbdSpan, SkillpackError, build_kbd,
                       check_kbd, generate_completion, render_kbd,
                       write_kbd)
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
    file = check_kbd(
        "Press <kbd>Ctrl</kbd>+<kbd>C</kbd> now.\n", source="a.md")
    assert [(s.marker, s.text, s.kind) for s in file.spans] == [
        ("<kbd>", "Ctrl", "plain"),
        ("<kbd>", "C", "plain"),
    ]
    assert all(isinstance(s, KbdSpan) for s in file.spans)
    assert file.spans[0].source == "a.md"
    assert file.spans[0].line == 1
    assert file.spans[0].column == 7
    assert file.spans[0].end_line == 1
    assert file.spans[0].words == 1
    assert file.spans[0].attributes == ""
    assert not file.spans[0].empty
    assert file.issues == []
    assert KBD_KINDS == ("plain", "attributed")


def test_uppercase_and_mixed_case_tags_count():
    # Tag names are case-insensitive, as in HTML; case alone
    # is never an issue.
    file = check_kbd("<KBD>Ctrl</KBD> and <Kbd>Alt</kBd>\n")
    assert [s.text for s in file.spans] == ["Ctrl", "Alt"]
    assert [s.marker for s in file.spans] == ["<KBD>", "<Kbd>"]
    assert file.issues == []


def test_attributes_allowed_and_recorded():
    file = check_kbd(
        "<kbd class=\"key\">Ctrl</kbd> "
        "<kbd id=save data-x='1'>S</kbd> <kbd hidden>F1</kbd>\n")
    assert [s.kind for s in file.spans] == ["attributed"] * 3
    assert file.spans[0].attributes == 'class="key"'
    assert file.spans[0].marker == '<kbd class="key">'
    assert file.spans[1].attributes == "id=save data-x='1'"
    assert file.issues == []


def test_span_may_wrap_inside_paragraph():
    file = check_kbd("press <kbd>Page\nDown</kbd> twice\n")
    assert [s.text for s in file.spans] == ["Page Down"]
    assert file.spans[0].words == 2
    assert file.spans[0].end_line == 2
    assert file.issues == []


def test_unbalanced_opener_flagged():
    file = check_kbd("press <kbd>Ctrl\nstill going\n")
    assert file.spans == []
    assert kinds(file) == ["unbalanced_kbd"]
    assert file.issues[0].line == 1
    assert "unbalanced '<kbd>' never closes" \
        in file.issues[0].message
    assert "closing '</kbd>'" in file.issues[0].message


def test_stray_closer_flagged():
    file = check_kbd("press Ctrl</kbd> done\n")
    assert file.spans == []
    assert kinds(file) == ["unbalanced_kbd"]
    assert "closes nothing" in file.issues[0].message


def test_empty_kbd_flagged():
    file = check_kbd("a <kbd></kbd> b and <kbd>  </kbd> c\n")
    assert [(s.text, s.empty) for s in file.spans] == [
        ("", True), ("", True)]
    assert kinds(file) == ["empty_kbd"] * 2
    assert "nothing inside it" in file.issues[0].message


def test_span_crossing_blank_line_flagged():
    file = check_kbd("press <kbd>Ctrl\n\nC</kbd> end\n")
    assert [s.text for s in file.spans] == ["Ctrl C"]
    assert kinds(file) == ["kbd_spans_blank_line"]
    assert "spans a blank line" in file.issues[0].message


def test_nested_kbd_flagged_but_inventoried():
    file = check_kbd(
        "<kbd><kbd>Ctrl</kbd>+<kbd>C</kbd></kbd>\n")
    assert [s.text for s in file.spans] == [
        "Ctrl+C", "Ctrl", "C"]
    assert kinds(file) == ["nested_kbd"] * 2
    assert "one key per span" in file.issues[0].message


def test_overlong_content_flagged():
    long_key = "x" * (KBD_MAX_TEXT_LENGTH + 1)
    file = check_kbd(
        f"<kbd>{long_key}</kbd> and "
        f"<kbd>{'y' * KBD_MAX_TEXT_LENGTH}</kbd>\n")
    assert len(file.spans) == 2
    assert kinds(file) == ["overlong_kbd"]
    assert "over the 32-character key limit" \
        in file.issues[0].message


def test_malformed_variants_flagged():
    file = check_kbd(
        "<kbd/> and < kbd>Ctrl</kbd> and </ kbd> and "
        "<kbd class=>Alt</kbd> and <kbd>Shift</kbd class=x>\n")
    # The well-formed spans still count; the spaced opener
    # leaves its closer stray.
    assert [s.text for s in file.spans] == ["Alt", "Shift"]
    # Issues sort by line, then kind.
    assert kinds(file) == ["malformed_kbd"] * 5 + [
        "unbalanced_kbd"]
    messages = " ".join(issue.message for issue in file.issues)
    assert "self-closing" in messages
    assert "space after '<'" in messages
    assert "not well-formed" in messages
    assert "closing tags" in messages


def test_unterminated_tag_flagged():
    file = check_kbd("press <kbd>Ctrl</kbd> then <kbd class=\"key\"")
    assert [s.text for s in file.spans] == ["Ctrl"]
    assert kinds(file) == ["malformed_kbd"]
    assert "never ends with '>'" in file.issues[0].message


def test_other_elements_left_alone():
    file = check_kbd(
        "<kbdfoo>not a key</kbdfoo> and <span>Ctrl</span> "
        "and a < b, but <kbd>C</kbd> counts\n")
    assert [s.text for s in file.spans] == ["C"]
    assert file.issues == []


def test_escaped_tag_ignored():
    file = check_kbd(
        "write \\<kbd>Ctrl\\</kbd> but <kbd>this</kbd> counts\n")
    assert [s.text for s in file.spans] == ["this"]
    assert file.issues == []


def test_fenced_code_and_frontmatter_skipped():
    text = ("---\nname: x\ndescription: <kbd>front</kbd>\n"
            "---\n\n```html\n<kbd>fenced</kbd>\n```\n\n"
            "plain <kbd>body</kbd> text.\n")
    file = check_kbd(text)
    assert [s.text for s in file.spans] == ["body"]
    assert file.issues == []


def test_inline_code_skipped():
    file = check_kbd(
        "write `<kbd>example</kbd>` not <kbd>this</kbd>\n")
    assert [s.text for s in file.spans] == ["this"]
    assert file.issues == []


def test_html_comment_and_other_tag_skipped():
    file = check_kbd(
        "<!-- <kbd>hidden</kbd> --> text <kbd>shown</kbd> "
        "<span title=\"<kbd>attr</kbd>\">x</span> "
        "<!-- open <kbd>x</kbd>\n")
    assert [s.text for s in file.spans] == ["shown"]
    assert file.issues == []


def test_comment_shown_as_code_is_text():
    file = check_kbd(
        "the `<!-- <kbd>x</kbd> -->` marker, and "
        "<kbd>y</kbd> done.\n")
    assert [s.text for s in file.spans] == ["y"]
    assert file.issues == []


def test_link_text_checked_destination_skipped():
    file = check_kbd(
        "[<kbd>Ctrl</kbd>](https://example.com/<kbd>) and "
        "https://example.com/kbd bare\n\n"
        "[r]: https://example.com/<kbd>\n")
    assert [s.text for s in file.spans] == ["Ctrl"]
    assert file.issues == []


def test_markup_and_entities_inside_span_kept_as_text():
    file = check_kbd(
        "<kbd><b>Ctrl</b></kbd> <kbd>`Alt`</kbd> "
        "<kbd>&lt;</kbd> <kbd>*</kbd>\n")
    assert [s.text for s in file.spans] == ["Ctrl", "Alt", "<", "*"]
    assert file.issues == []


def test_code_inside_span_does_not_close_it():
    file = check_kbd("<kbd>`</kbd>`</kbd> done\n")
    assert [s.text for s in file.spans] == ["</kbd>"]
    assert file.issues == []


def test_blockquoted_kbd():
    file = check_kbd("> press <kbd>Ctrl\n> C</kbd>\n")
    assert [s.text for s in file.spans] == ["Ctrl C"]
    assert file.issues == []


def test_no_kbd_no_issues():
    file = check_kbd("plain prose, nothing special.\n")
    assert file.spans == []
    assert file.issues == []


def test_build_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha", body="<kbd>Ctrl</kbd>\n")
    make_skill(tmp_path, "beta", body="empty <kbd></kbd> here\n")
    report = build_kbd(tmp_path)
    assert isinstance(report, KbdReport)
    assert report.kind == "library"
    assert report.summary["files"] == 2
    assert report.summary["spans"] == 2
    assert report.summary["plain"] == 2
    assert report.summary["attributed"] == 0
    assert report.summary["empty"] == 1
    assert report.summary["files_with_issues"] == 1
    assert report.summary["files_without_kbd"] == 0
    assert report.any_issues
    one = build_kbd(tmp_path / "alpha")
    assert one.kind == "skill"
    assert not one.any_issues


def test_build_single_file(tmp_path):
    doc = tmp_path / "notes.md"
    doc.write_text("<kbd>Ctrl</kbd>\n", encoding="utf-8")
    report = build_kbd(doc)
    assert report.kind == "file"
    assert report.summary["spans"] == 1
    assert report.files[0].path == "notes.md"


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError):
        build_kbd(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("<kbd>Ctrl</kbd>\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_kbd(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_kbd(empty)


def test_symlinked_path_refused(tmp_path):
    make_skill(tmp_path, "alpha", body="<kbd>Ctrl</kbd>\n")
    link = tmp_path / "link"
    try:
        link.symlink_to(tmp_path / "alpha", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        build_kbd(link)


def test_symlinked_file_inside_skill_skipped(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="<kbd>Ctrl</kbd>\n")
    outside = tmp_path / "outside.md"
    outside.write_text("<kbd>outside</kbd>\n", encoding="utf-8")
    try:
        (skill / "linked.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    report = build_kbd(skill)
    assert report.summary["files"] == 1
    assert report.summary["spans"] == 1
    assert not report.any_issues


def test_unreadable_file_is_error_not_fatal(tmp_path):
    make_skill(tmp_path, "alpha", body="<kbd>Ctrl</kbd>\n",
               files={"bad.md": b"\xff\xfe <kbd>x</kbd>"})
    report = build_kbd(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["spans"] == 1


def test_render_and_json_shape(tmp_path):
    make_skill(
        tmp_path, "alpha",
        body="<kbd>Ctrl</kbd> and <kbd class=\"k\"></kbd> here\n")
    report = build_kbd(tmp_path / "alpha")
    text = render_kbd(report)
    assert "1 plain" in text
    assert "1 attributed" in text
    assert "[empty]" in text
    data = report.to_dict()
    assert set(data) == {"path", "kind", "summary", "files"}
    span = data["files"][0]["spans"][0]
    assert span["text"] == "Ctrl"
    assert span["kind"] == "plain"
    assert span["marker"] == "<kbd>"
    assert span["attributes"] == ""
    assert span["empty"] is False
    assert json.dumps(data)


def test_write_atomic_and_refusals(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="<kbd>Ctrl</kbd>\n")
    report = build_kbd(skill)
    out = tmp_path / "deep" / "report.txt"
    assert write_kbd(report, out) == out
    assert "1 span(s)" in out.read_text(encoding="utf-8")
    out_json = tmp_path / "report.json"
    write_kbd(report, out_json, as_json=True)
    assert json.loads(out_json.read_text(encoding="utf-8"))[
        "summary"]["spans"] == 1
    with pytest.raises(SkillpackError):
        write_kbd(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(out)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        write_kbd(report, link)


def test_write_keeps_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha", body="<kbd>Ctrl</kbd>\n")
    out = tmp_path / "report.txt"
    out.write_text("old\n", encoding="utf-8")
    os.chmod(out, 0o640)
    write_kbd(build_kbd(skill), out)
    assert oct(out.stat().st_mode & 0o777) == "0o640"


def test_cli_exit_codes(tmp_path, capsys):
    make_skill(tmp_path, "alpha", body="<kbd>Ctrl</kbd>\n")
    make_skill(tmp_path, "beta", body="empty <kbd></kbd> here\n")
    assert main(["kbd", str(tmp_path / "alpha")]) == 0
    assert "1 span(s)" in capsys.readouterr().out
    assert main(["kbd", str(tmp_path / "beta")]) == 0
    capsys.readouterr()
    assert main(["kbd", str(tmp_path / "beta"),
                 "--strict"]) == 1
    capsys.readouterr()
    assert main(["kbd", str(tmp_path / "alpha"),
                 "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["spans"] == 1
    out = tmp_path / "out.txt"
    assert main(["kbd", str(tmp_path / "alpha"),
                 "-o", str(out)]) == 0
    assert "->" in capsys.readouterr().out
    assert out.is_file()
    assert main(["kbd", str(tmp_path / "missing")]) == 1
    capsys.readouterr()


def test_completion_includes_command():
    from skillpack.cli import build_parser
    for shell in ("bash", "zsh", "fish"):
        assert "kbd" in generate_completion(
            shell, build_parser())
