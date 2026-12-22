"""Tests for ``skillpack catalog`` HTML library catalog (0.32.0).

One self-contained page: name, description, version/author, tags,
validation status with errors, file/word counts, recorded source;
searchable/filterable with inline JS, no external assets, all user
content HTML-escaped, deterministic ordering, invalid skills shown
instead of crashing, stdout without -o.
"""

import html

import pytest

from skillpack import (DEFAULT_CATALOG_TITLE, SkillpackError,
                       build_catalog, record_install, render_catalog,
                       write_catalog)
from skillpack.cli import main


def write(folder, frontmatter="", body="# Demo\n\nDo the thing well.\n",
          files=()):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\n{frontmatter}---\n\n{body}",
        encoding="utf-8")
    for name in files:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("supporting\n", encoding="utf-8")
    return folder


FULL = ("description: Use when demoing. Does the thing.\n"
        "version: 1.2.0\nauthor: Ada\ntags: [demo, sample]\n")


def test_catalog_lists_skill_details(tmp_path):
    write(tmp_path / "alpha", FULL, files=("notes.md",))
    record_install(tmp_path, "alpha", "github:ada/pack/skills/alpha",
                   "1.2.0")
    report = build_catalog(tmp_path)
    assert report.title == DEFAULT_CATALOG_TITLE
    assert report.summary == {"skills": 1, "valid": 1, "invalid": 0,
                              "tags": 2}
    entry = report.skills[0]
    assert entry.name == "alpha" and entry.ok and entry.status == "valid"
    assert entry.version == "1.2.0" and entry.author == "Ada"
    assert entry.tags == ["demo", "sample"]
    assert entry.files == 2 and entry.words > 0
    assert entry.source == "github:ada/pack/skills/alpha"
    page = report.to_html()
    for text in ("alpha", "Use when demoing.", "version 1.2.0", "by Ada",
                 "demo", "sample", "valid", "2 file(s)",
                 "github:ada/pack/skills/alpha"):
        assert text in page


def test_page_is_self_contained_and_filterable(tmp_path):
    write(tmp_path / "alpha", FULL)
    page = render_catalog(tmp_path)
    assert page.startswith("<!DOCTYPE html>")
    assert "<style>" in page and "<script>" in page
    assert 'id="catalog-search"' in page
    assert 'id="catalog-status"' in page
    assert 'id="catalog-tag"' in page
    assert 'data-status="valid"' in page
    assert 'data-tags="demo sample"' in page
    # No external assets or network references of any kind.
    for marker in ("http://", "https://", "<link", "src=", "@import",
                   "url("):
        assert marker not in page


def test_user_content_is_html_escaped(tmp_path):
    write(tmp_path / "alpha",
          'description: Use <script>alert("x")</script> & "quotes" here.\n'
          "version: 1.0.0\nauthor: <b>Ada</b>\n"
          "tags: [demo]\n")
    record_install(tmp_path, "alpha", '"><img src=x onerror=alert(1)>',
                   "1.0.0")
    page = render_catalog(tmp_path, title="<My> & Catalog")
    assert "<title>&lt;My&gt; &amp; Catalog</title>" in page
    assert '<script>alert("x")</script>' not in page
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in page
    assert "<b>Ada</b>" not in page and "&lt;b&gt;Ada&lt;/b&gt;" in page
    assert "<img" not in page
    assert "&quot;&gt;&lt;img" in page


def test_invalid_skill_shown_with_errors(tmp_path):
    write(tmp_path / "good", FULL)
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "SKILL.md").write_text("no frontmatter at all\n",
                                     encoding="utf-8")
    (tmp_path / "empty-folder").mkdir()
    report = build_catalog(tmp_path)
    assert [s.name for s in report.skills] == [
        "broken", "empty-folder", "good"]
    assert report.summary["invalid"] == 2
    page = report.to_html()
    assert page.count('data-status="invalid"') == 2
    broken_entry = report.skills[0]
    assert not broken_entry.ok and broken_entry.errors
    for error in broken_entry.errors:
        assert html.escape(error, quote=True) in page
    assert "invalid" in page


def test_empty_library_renders_empty_page(tmp_path):
    report = build_catalog(tmp_path)
    assert report.skills == []
    assert report.summary == {"skills": 0, "valid": 0, "invalid": 0,
                              "tags": 0}
    page = report.to_html()
    assert "No skills found in this library yet." in page
    assert 'id="catalog-search"' in page


def test_ordering_is_deterministic(tmp_path):
    for name in ("zeta", "alpha", "mid"):
        write(tmp_path / name,
              "description: Use when testing order. Fine.\n"
              "tags: [Zulu, apple]\n")
    first = render_catalog(tmp_path)
    assert first == render_catalog(tmp_path)
    assert first.index(">alpha<") < first.index(">mid<") \
        < first.index(">zeta<")
    # Tag filter options alphabetical, case-insensitive.
    assert first.index('value="apple"') < first.index('value="zulu"')


def test_hidden_folders_skipped(tmp_path):
    write(tmp_path / "alpha", FULL)
    write(tmp_path / ".hidden", FULL)
    assert [s.name for s in build_catalog(tmp_path).skills] == ["alpha"]


def test_missing_directory_is_an_error(tmp_path):
    with pytest.raises(SkillpackError):
        build_catalog(tmp_path / "nope")


def test_write_catalog_creates_file_and_parents(tmp_path):
    write(tmp_path / "lib" / "alpha", FULL)
    output = write_catalog(tmp_path / "lib",
                           tmp_path / "out" / "deep" / "catalog.html",
                           title="My Skills")
    assert output.is_file()
    page = output.read_text(encoding="utf-8")
    assert "<title>My Skills</title>" in page and "alpha" in page
    # Regenerating overwrites with the same deterministic page.
    assert write_catalog(tmp_path / "lib", output,
                         title="My Skills").read_text(
                             encoding="utf-8") == page


def test_cli_stdout_when_no_output(tmp_path, capsys):
    write(tmp_path / "alpha", FULL)
    assert main(["catalog", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("<!DOCTYPE html>") and "alpha" in out


def test_cli_output_file_and_title(tmp_path, capsys):
    write(tmp_path / "alpha", FULL)
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "SKILL.md").write_text("junk\n", encoding="utf-8")
    output = tmp_path / "catalog.html"
    # Invalid skills are shown, not fatal: exit 0.
    assert main(["catalog", str(tmp_path), "-o", str(output),
                 "--title", "Team Skills"]) == 0
    out = capsys.readouterr().out
    assert "catalog: 2 skill(s) (1 valid, 1 invalid)" in out
    page = output.read_text(encoding="utf-8")
    assert "<title>Team Skills</title>" in page
    assert 'data-status="invalid"' in page


def test_cli_missing_directory_errors(tmp_path, capsys):
    assert main(["catalog", str(tmp_path / "nope")]) == 1
    assert "error:" in capsys.readouterr().err


def test_to_dict_shape(tmp_path):
    write(tmp_path / "alpha", FULL)
    data = build_catalog(tmp_path, title="T").to_dict()
    assert data["title"] == "T"
    assert data["summary"]["skills"] == 1
    skill = data["skills"][0]
    assert skill["status"] == "valid" and skill["source"] is None
    assert skill["tags"] == ["demo", "sample"]
