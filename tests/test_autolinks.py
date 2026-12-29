"""Tests for ``skillpack autolinks`` checking (0.58.0)."""

import json
import os

import pytest

from skillpack import (AUTOLINK_KINDS, Autolink, AutolinksReport,
                       SkillpackError, build_autolinks,
                       check_autolinks, generate_completion,
                       render_autolinks, write_autolinks)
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


def test_uri_and_email_autolinks_inventoried():
    file = check_autolinks(
        "See <https://example.com/a?b=1> now.\n"
        "Mail <name@example.com> or <mailto:name@example.com>.\n",
        source="a.md")
    assert [(a.text, a.kind, a.valid) for a in file.autolinks] == [
        ("<https://example.com/a?b=1>", "uri", True),
        ("<name@example.com>", "email", True),
        ("<mailto:name@example.com>", "uri", True),
    ]
    assert all(isinstance(a, Autolink) for a in file.autolinks)
    assert file.autolinks[0].source == "a.md"
    assert file.autolinks[0].line == 1
    assert file.autolinks[0].column == 5
    assert file.autolinks[0].target == "https://example.com/a?b=1"
    assert file.autolinks[1].target == "mailto:name@example.com"
    assert file.issues == []
    assert AUTOLINK_KINDS == ("uri", "email", "bare-url",
                              "bare-email", "empty")


def test_other_schemes_are_uri_autolinks():
    file = check_autolinks(
        "<HTTPS://EXAMPLE.COM> <ftp://files.example.com/x> "
        "<tel:+92-300-1234567> <doi:10.1000/xyz123>\n")
    assert [a.kind for a in file.autolinks] == ["uri"] * 4
    assert all(a.valid for a in file.autolinks)
    assert file.issues == []


def test_missing_scheme_flagged():
    file = check_autolinks(
        "<example.com> <www.example.com/x> "
        "<example.com:8080/path> <//example.com>\n")
    assert [a.kind for a in file.autolinks] == ["uri"] * 4
    assert not any(a.valid for a in file.autolinks)
    assert kinds(file) == ["malformed_autolink"] * 4
    assert "missing its scheme" in file.issues[0].message
    assert "'<https://example.com>'" in file.issues[0].message
    assert "'<https://www.example.com/x>'" \
        in file.issues[1].message


def test_empty_autolinks_flagged():
    file = check_autolinks("a <> b and < > c\n")
    assert [(a.text, a.kind, a.valid) for a in file.autolinks] == [
        ("<>", "empty", False), ("< >", "empty", False)]
    assert kinds(file) == ["empty_autolink"] * 2
    assert "points nowhere" in file.issues[0].message


def test_space_inside_autolink_flagged():
    file = check_autolinks(
        "<https://example.com/a b> and < https://example.com>\n")
    assert kinds(file) == ["malformed_autolink"] * 2
    assert "space inside" in file.issues[0].message
    assert "%20" in file.issues[0].message


def test_missing_closing_bracket_flagged():
    file = check_autolinks(
        "see <https://example.com/path and more\n"
        "mail <name@example.com\n")
    assert [(a.text, a.kind) for a in file.autolinks] == [
        ("<https://example.com/path", "uri"),
        ("<name@example.com", "email"),
    ]
    assert kinds(file) == ["malformed_autolink"] * 2
    assert "missing its closing '>'" in file.issues[0].message
    assert "'<https://example.com/path>'" \
        in file.issues[0].message


def test_scheme_without_address_flagged():
    file = check_autolinks("<https:>\n<https://>\n<mailto:>\n")
    assert kinds(file) == [
        "malformed_autolink", "malformed_autolink",
        "invalid_email_autolink"]
    assert "no address after it" in file.issues[0].message


def test_invalid_scheme_flagged():
    file = check_autolinks(
        "<1https://example.com> <ht_tp://example.com>\n")
    assert kinds(file) == ["malformed_autolink"] * 2


def test_invalid_email_autolinks_flagged():
    file = check_autolinks(
        "<name@example> <name@> <@example.com> "
        "<na..me@example.com> <.name@example.com> "
        "<name@-example.com> <name@example-.com> "
        "<name@example.c> <mailto:not-an-email>\n")
    assert [a.kind for a in file.autolinks] == ["email"] * 9
    assert kinds(file) == ["invalid_email_autolink"] * 9
    assert "<name@example.com>" in file.issues[0].message


def test_email_with_spaces_flagged():
    file = check_autolinks(
        "<name @example.com> <name@ example.com> "
        "<name@example.com >\n")
    assert kinds(file) == ["invalid_email_autolink"] * 3


def test_bare_url_flagged():
    file = check_autolinks(
        "see https://example.com/a and http://example.com "
        "and ftp://files.example.com/x end\n")
    assert [(a.text, a.kind) for a in file.autolinks] == [
        ("https://example.com/a", "bare-url"),
        ("http://example.com", "bare-url"),
        ("ftp://files.example.com/x", "bare-url"),
    ]
    assert kinds(file) == ["bare_url"] * 3
    assert "'<https://example.com/a>'" in file.issues[0].message
    assert "[text](https://example.com/a)" \
        in file.issues[0].message


def test_bare_www_and_mailto_flagged():
    file = check_autolinks(
        "visit www.example.com/x, or mailto:name@example.com\n")
    assert [(a.text, a.target) for a in file.autolinks] == [
        ("www.example.com/x", "https://www.example.com/x"),
        ("mailto:name@example.com", "mailto:name@example.com"),
    ]
    assert kinds(file) == ["bare_url"] * 2
    assert "'<https://www.example.com/x>'" \
        in file.issues[0].message


def test_bare_email_flagged():
    file = check_autolinks(
        "mail name.surname+tag@example.co.uk today\n")
    assert [(a.text, a.kind, a.target) for a in file.autolinks] == [
        ("name.surname+tag@example.co.uk", "bare-email",
         "mailto:name.surname+tag@example.co.uk")]
    assert kinds(file) == ["bare_email"]
    assert "'<name.surname+tag@example.co.uk>'" \
        in file.issues[0].message


def test_bare_sentence_punctuation_trimmed():
    file = check_autolinks(
        "(see https://example.com/a). Mail name@example.com, "
        "or (https://example.com/b_(c))!\n")
    assert [a.text for a in file.autolinks] == [
        "https://example.com/a", "name@example.com",
        "https://example.com/b_(c)"]


def test_bare_inside_angle_not_double_counted():
    file = check_autolinks(
        "<www.example.com> and <https://example.com/a b>\n")
    assert [a.kind for a in file.autolinks] == ["uri", "uri"]
    assert kinds(file) == ["malformed_autolink"] * 2


def test_placeholders_and_comparisons_clean():
    file = check_autolinks(
        "# Lock — <character name>\n"
        "Age: <age, build, hair — specific>\n"
        "Path: <file/path of the frame>, act <n>, <@handle>\n"
        "a < b, under <3s, List<String>, <note: see below>\n"
        "example.com and notes.md are just names here\n")
    assert file.autolinks == []
    assert file.issues == []


def test_proper_links_and_images_not_flagged():
    file = check_autolinks(
        "[text](https://example.com) "
        "![alt name@example.com](https://example.com/i.png) "
        "[https://example.com](https://example.com) "
        "[name@example.com](mailto:name@example.com) "
        "[a [b] c](https://example.com) "
        "[x](<https://example.com/a>)\n")
    assert file.autolinks == []
    assert file.issues == []


def test_reference_links_and_definitions_not_flagged():
    file = check_autolinks(
        "[text][r] [https://example.com] [name@example.com] "
        "[www.example.com] [shortcut]\n\n"
        "[r]: https://example.com \"title https://example.com\"\n"
        "[shortcut]: <https://example.com>\n")
    assert file.autolinks == []
    assert file.issues == []


def test_footnote_definition_prose_checked():
    file = check_autolinks(
        "text[^1]\n\n[^1]: see https://example.com\n")
    assert [a.kind for a in file.autolinks] == ["bare-url"]
    assert kinds(file) == ["bare_url"]


def test_html_tags_and_attributes_not_flagged():
    file = check_autolinks(
        '<a href="https://example.com">x</a> '
        '<img src="https://example.com/i.png" alt="y"> '
        '<div class="z">w</div> <br> </p>\n')
    assert file.autolinks == []
    assert file.issues == []


def test_fenced_code_and_frontmatter_skipped():
    text = ("---\nname: x\ndescription: https://example.com\n"
            "---\n\n```bash\ncurl https://example.com <>\n```\n\n"
            "plain <https://example.com> text.\n")
    file = check_autolinks(text)
    assert [a.text for a in file.autolinks] == [
        "<https://example.com>"]
    assert file.issues == []


def test_inline_code_skipped():
    file = check_autolinks(
        "write `https://example.com` or `<name@example.com>` "
        "not <https://example.com>\n")
    assert [a.text for a in file.autolinks] == [
        "<https://example.com>"]
    assert file.issues == []


def test_html_comment_skipped():
    file = check_autolinks(
        "<!-- https://example.com <> --> text "
        "<https://example.com> <!-- unclosed https://x.example\n")
    assert [a.text for a in file.autolinks] == [
        "<https://example.com>"]
    assert file.issues == []


def test_comment_shown_as_code_is_text():
    file = check_autolinks(
        "the `<!-- https://example.com -->` marker, and "
        "<https://example.com> done.\n")
    assert [a.text for a in file.autolinks] == [
        "<https://example.com>"]
    assert file.issues == []


def test_escaped_brackets_and_at_are_literal():
    file = check_autolinks(
        "\\<https://example.com> and foo\\@example.com "
        "but <https://example.com>\n")
    assert [a.text for a in file.autolinks] == [
        "<https://example.com>"]
    assert file.issues == []


def test_ssh_and_package_addresses_clean():
    file = check_autolinks(
        "clone git@github.com:owner/repo, pin pkg@1.2.3, "
        "scope @scope/name, handle @someone\n")
    assert file.autolinks == []
    assert file.issues == []


def test_no_autolinks_no_issues():
    file = check_autolinks("plain prose, nothing special.\n")
    assert file.autolinks == []
    assert file.issues == []


def test_build_skill_and_library(tmp_path):
    make_skill(tmp_path, "alpha",
               body="<https://example.com> <name@example.com>\n")
    make_skill(tmp_path, "beta",
               body="bare https://example.com and <>\n")
    report = build_autolinks(tmp_path)
    assert isinstance(report, AutolinksReport)
    assert report.kind == "library"
    assert report.summary["files"] == 2
    assert report.summary["autolinks"] == 4
    assert report.summary["uri"] == 1
    assert report.summary["email"] == 1
    assert report.summary["bare_urls"] == 1
    assert report.summary["empty"] == 1
    assert report.summary["valid"] == 2
    assert report.summary["files_with_issues"] == 1
    assert report.summary["files_without_autolinks"] == 0
    assert report.any_issues
    one = build_autolinks(tmp_path / "alpha")
    assert one.kind == "skill"
    assert not one.any_issues


def test_build_single_file(tmp_path):
    doc = tmp_path / "notes.md"
    doc.write_text("https://example.com\n", encoding="utf-8")
    report = build_autolinks(doc)
    assert report.kind == "file"
    assert report.summary["autolinks"] == 1
    assert report.files[0].path == "notes.md"


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError):
        build_autolinks(tmp_path / "missing")
    plain = tmp_path / "notes.txt"
    plain.write_text("https://example.com\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_autolinks(plain)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SkillpackError):
        build_autolinks(empty)


def test_symlinked_path_refused(tmp_path):
    make_skill(tmp_path, "alpha", body="<https://example.com>\n")
    link = tmp_path / "link"
    try:
        link.symlink_to(tmp_path / "alpha", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        build_autolinks(link)


def test_symlinked_file_inside_skill_skipped(tmp_path):
    skill = make_skill(tmp_path, "alpha",
                       body="<https://example.com>\n")
    outside = tmp_path / "outside.md"
    outside.write_text("https://example.com\n", encoding="utf-8")
    try:
        (skill / "linked.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    report = build_autolinks(skill)
    assert report.summary["files"] == 1
    assert report.summary["autolinks"] == 1
    assert not report.any_issues


def test_unreadable_file_is_error_not_fatal(tmp_path):
    make_skill(tmp_path, "alpha", body="<https://example.com>\n",
               files={"bad.md": b"\xff\xfe https://example.com"})
    report = build_autolinks(tmp_path / "alpha")
    assert report.summary["errors"] == 1
    assert report.summary["autolinks"] == 1


def test_render_and_json_shape(tmp_path):
    make_skill(tmp_path, "alpha",
               body="<https://example.com> and www.example.com\n")
    report = build_autolinks(tmp_path / "alpha")
    text = render_autolinks(report)
    assert "1 uri" in text
    assert "1 bare-url" in text
    assert "[bare url]" in text
    assert "[not linked]" in text
    data = report.to_dict()
    assert set(data) == {"path", "kind", "summary", "files"}
    link = data["files"][0]["autolinks"][0]
    assert link["text"] == "<https://example.com>"
    assert link["kind"] == "uri"
    assert link["target"] == "https://example.com"
    assert link["valid"] is True
    assert json.dumps(data)


def test_write_atomic_and_refusals(tmp_path):
    skill = make_skill(tmp_path, "alpha",
                       body="<https://example.com>\n")
    report = build_autolinks(skill)
    out = tmp_path / "deep" / "report.txt"
    assert write_autolinks(report, out) == out
    assert "1 autolink(s)" in out.read_text(encoding="utf-8")
    out_json = tmp_path / "report.json"
    write_autolinks(report, out_json, as_json=True)
    assert json.loads(out_json.read_text(encoding="utf-8"))[
        "summary"]["autolinks"] == 1
    with pytest.raises(SkillpackError):
        write_autolinks(report, skill / "SKILL.md")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(out)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(SkillpackError):
        write_autolinks(report, link)


def test_write_keeps_permissions(tmp_path):
    skill = make_skill(tmp_path, "alpha",
                       body="<https://example.com>\n")
    out = tmp_path / "report.txt"
    out.write_text("old\n", encoding="utf-8")
    os.chmod(out, 0o640)
    write_autolinks(build_autolinks(skill), out)
    assert oct(out.stat().st_mode & 0o777) == "0o640"


def test_cli_exit_codes(tmp_path, capsys):
    make_skill(tmp_path, "alpha", body="<https://example.com>\n")
    make_skill(tmp_path, "beta", body="bare https://example.com\n")
    assert main(["autolinks", str(tmp_path / "alpha")]) == 0
    assert "1 autolink(s)" in capsys.readouterr().out
    assert main(["autolinks", str(tmp_path / "beta")]) == 0
    capsys.readouterr()
    assert main(["autolinks", str(tmp_path / "beta"),
                 "--strict"]) == 1
    capsys.readouterr()
    assert main(["autolinks", str(tmp_path / "alpha"),
                 "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["autolinks"] == 1
    out = tmp_path / "out.txt"
    assert main(["autolinks", str(tmp_path / "alpha"),
                 "-o", str(out)]) == 0
    assert "->" in capsys.readouterr().out
    assert out.is_file()
    assert main(["autolinks", str(tmp_path / "missing")]) == 1
    capsys.readouterr()


def test_completion_includes_command():
    from skillpack.cli import build_parser
    for shell in ("bash", "zsh", "fish"):
        assert "autolinks" in generate_completion(
            shell, build_parser())
