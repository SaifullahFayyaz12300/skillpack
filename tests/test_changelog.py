"""Tests for ``skillpack changelog`` library-snapshot comparison.

Two snapshots — skills directory, freeze file, or lockfile on
either side — render as deterministic Markdown: added, removed,
and changed skills (version direction, source, pin, description),
unknown fields never reported, --check as a CI drift gate.
"""

import json

import pytest

from skillpack import (DEFAULT_CHANGELOG_TITLE, SkillpackError,
                       build_changelog, freeze_library, load_snapshot,
                       record_install, render_changelog, write_changelog,
                       write_freeze)
from skillpack.cli import main


def write(folder, frontmatter="", body="# Demo\n\nDo the thing well.\n"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\n{frontmatter}---\n\n{body}",
        encoding="utf-8")
    return folder


def skill(root, name, version="1.0.0", description=None, source=None,
          pinned=None):
    frontmatter = f"description: {description or 'Use when demoing.'}\n"
    if version:
        frontmatter += f"version: {version}\n"
    write(root / name, frontmatter)
    if source:
        record_install(root, name, source, version, pinned=pinned)
    return root / name


def freeze_file(path, entries):
    path.write_text(json.dumps({
        "format": 1, "tool": "skillpack",
        "skills": [{"name": name, "source": source, "version": version}
                   for name, source, version in entries],
    }), encoding="utf-8")
    return path


def test_added_removed_changed_unchanged(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    skill(old, "alpha", "1.0.0", source="github:ada/pack/alpha")
    skill(old, "beta", "1.0.0", source="github:ada/pack/beta")
    skill(old, "gamma", "1.0.0", source="github:ada/pack/gamma")
    skill(new, "alpha", "1.1.0", source="github:ada/pack/alpha")
    skill(new, "gamma", "1.0.0", source="github:ada/pack/gamma")
    skill(new, "delta", "0.1.0", source="github:ada/pack/delta")
    report = build_changelog(old, new)
    assert report.title == DEFAULT_CHANGELOG_TITLE
    assert report.summary == {"added": 1, "removed": 1, "changed": 1,
                              "unchanged": 1}
    assert report.any_changes
    assert [e.name for e in report.added] == ["delta"]
    assert [e.name for e in report.removed] == ["beta"]
    assert report.unchanged == ["gamma"]
    change = report.changed[0].changes[0]
    assert (change.field, change.old, change.new, change.detail) == \
        ("version", "1.0.0", "1.1.0", "upgrade")
    page = report.to_markdown()
    assert page.startswith("# Skill library changes\n")
    assert "1 added, 1 removed, 1 changed, 1 unchanged." in page
    assert "## Added" in page and "## Removed" in page
    assert "- **delta** v0.1.0 — from github:ada/pack/delta" in page
    assert "- **beta** v1.0.0 — from github:ada/pack/beta" in page
    assert "- **alpha**: version v1.0.0 -> v1.1.0 (upgrade)" in page
    # No local path embedded: safe to paste into release notes.
    assert str(tmp_path) not in page


def test_no_changes_renders_empty_changelog(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    for root in (old, new):
        skill(root, "alpha", "1.0.0", source="github:ada/pack/alpha")
    report = build_changelog(old, new)
    assert not report.any_changes
    page = report.to_markdown()
    assert "_No changes._" in page
    assert "## Added" not in page
    assert main(["changelog", str(old), str(new), "--check"]) == 0


def test_downgrade_and_version_added_removed(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    skill(old, "alpha", "2.0.0")
    skill(old, "beta", None)
    skill(old, "gamma", "1.0.0")
    skill(new, "alpha", "1.9.9")
    skill(new, "beta", "0.1.0")
    skill(new, "gamma", None)
    report = build_changelog(old, new)
    details = {c.name: c.changes[0].detail for c in report.changed}
    assert details == {"alpha": "downgrade", "beta": "version added",
                       "gamma": "version removed"}
    page = report.to_markdown()
    assert "version v2.0.0 -> v1.9.9 (downgrade)" in page
    assert "version — -> v0.1.0 (version added)" in page


def test_source_pin_and_description_changes(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    skill(old, "alpha", "1.0.0", description="Use when demoing a skill.",
          source="github:ada/pack/alpha", pinned=False)
    skill(new, "alpha", "1.0.0", description="Use when demoing well.",
          source="github:bob/pack/alpha", pinned=True)
    report = build_changelog(old, new)
    fields = [c.field for c in report.changed[0].changes]
    assert fields == ["source", "pinned", "description"]
    page = report.to_markdown()
    assert ("source github:ada/pack/alpha -> github:bob/pack/alpha; "
            "pinned; description changed") in page
    data = report.to_dict()
    description = data["changed"][0]["changes"][2]
    assert description["old"] == "Use when demoing a skill."
    assert description["new"] == "Use when demoing well."


def test_unpin_is_reported(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    skill(old, "alpha", "1.0.0", source="src", pinned=True)
    skill(new, "alpha", "1.0.0", source="src", pinned=False)
    report = build_changelog(old, new)
    assert "- **alpha**: unpinned" in report.to_markdown()


def test_freeze_against_directory_unknown_fields_skipped(tmp_path):
    library = tmp_path / "skills"
    skill(library, "alpha", "1.0.0", source="github:ada/pack/alpha",
          pinned=True)
    frozen = tmp_path / "before.json"
    write_freeze(freeze_library(library), frozen)
    # Freeze records no pin/description: comparing it with the very
    # library it came from must be a clean no-change report.
    report = build_changelog(frozen, library)
    assert report.old.kind == "freeze"
    assert report.new.kind == "directory"
    assert not report.any_changes
    skill(library, "beta", "0.1.0", source="github:ada/pack/beta")
    report = build_changelog(frozen, library)
    assert [e.name for e in report.added] == ["beta"]
    assert report.unchanged == ["alpha"]


def test_lockfile_snapshot(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    skill(old, "alpha", "1.0.0", source="github:ada/pack/alpha",
          pinned=True)
    skill(new, "alpha", "1.0.0", source="github:ada/pack/alpha",
          pinned=False)
    report = build_changelog(old / ".skillpack-lock.json",
                             new / ".skillpack-lock.json")
    assert report.old.kind == report.new.kind == "lockfile"
    assert [c.field for c in report.changed[0].changes] == ["pinned"]


def test_unrecorded_folder_has_unknown_source(tmp_path):
    old = freeze_file(tmp_path / "before.json",
                      [("alpha", "github:ada/pack/alpha", "1.0.0")])
    new = tmp_path / "new"
    skill(new, "alpha", "1.0.0")  # no lockfile entry: source unknown
    report = build_changelog(old, new)
    assert not report.any_changes
    assert report.unchanged == ["alpha"]


def test_orphan_lock_entry_counts_as_present(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    skill(old, "alpha", "1.0.0", source="github:ada/pack/alpha")
    new.mkdir()
    record_install(new, "alpha", "github:ada/pack/alpha", "1.0.0")
    report = build_changelog(old, new)
    assert not report.any_changes


def test_sorted_and_deterministic(tmp_path):
    old = freeze_file(tmp_path / "before.json", [])
    new = freeze_file(tmp_path / "after.json", [
        ("zebra", "src-z", "1.0.0"), ("Alpha", "src-a", "1.0.0"),
        ("middle", "src-m", "1.0.0")])
    first = render_changelog(old, new)
    assert first == render_changelog(old, new)
    assert [e.name for e in build_changelog(old, new).added] == \
        ["Alpha", "middle", "zebra"]


def test_markdown_in_names_and_sources_is_escaped(tmp_path):
    old = freeze_file(tmp_path / "before.json", [])
    new = freeze_file(tmp_path / "after.json",
                      [("al|pha", "src `code` [x] *y*", "1.0.0")])
    page = render_changelog(old, new, title="Changes\n# injected")
    assert page.startswith("# Changes # injected\n")
    assert "- **al\\|pha** v1.0.0 — from src \\`code\\` \\[x\\] \\*y\\*" \
        in page


def test_missing_and_malformed_snapshots_are_errors(tmp_path):
    good = freeze_file(tmp_path / "good.json", [])
    with pytest.raises(SkillpackError, match="does not exist"):
        build_changelog(tmp_path / "nope", good)
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    with pytest.raises(SkillpackError, match="not valid JSON"):
        load_snapshot(bad)
    bad.write_text(json.dumps({"skills": "nope"}), encoding="utf-8")
    with pytest.raises(SkillpackError, match="unexpected shape"):
        load_snapshot(bad)
    bad.write_text(json.dumps({"format": 1, "skills": [
        {"name": "alpha"}, {"name": "alpha"}]}), encoding="utf-8")
    with pytest.raises(SkillpackError, match="lists alpha twice"):
        load_snapshot(bad)
    bad.write_text(json.dumps({"format": 1, "skills": [
        {"name": "alpha", "pinned": "yes"}]}), encoding="utf-8")
    with pytest.raises(SkillpackError, match="non-boolean pinned"):
        load_snapshot(bad)


def test_duplicate_folder_names_are_an_error(tmp_path):
    root = tmp_path / "skills"
    write(root / "one", "description: Use when demoing.\n")
    write(root / "two", "description: Use when demoing.\n")
    (root / "two" / "SKILL.md").write_text(
        "---\nname: one\ndescription: Use when demoing.\n---\n\n# Two\n",
        encoding="utf-8")
    with pytest.raises(SkillpackError, match="two folders claiming"):
        load_snapshot(root)


def test_cli_stdout_json_output_and_check(tmp_path, capsys):
    old = freeze_file(tmp_path / "before.json",
                      [("alpha", "src", "1.0.0")])
    new = freeze_file(tmp_path / "after.json",
                      [("alpha", "src", "1.1.0"), ("beta", "src", None)])
    assert main(["changelog", str(old), str(new)]) == 0
    out = capsys.readouterr().out
    assert "## Added" in out and "## Changed" in out
    assert main(["changelog", str(old), str(new), "--check"]) == 1
    capsys.readouterr()
    assert main(["changelog", str(old), str(new), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"] == {"added": 1, "removed": 0, "changed": 1,
                               "unchanged": 0}
    assert data["any_changes"] is True
    assert data["old"]["kind"] == "freeze"
    destination = tmp_path / "notes" / "CHANGELOG-lib.md"
    assert main(["changelog", str(old), str(new), "-o",
                 str(destination), "--title", "June update"]) == 0
    out = capsys.readouterr().out
    assert "changelog: 1 added, 0 removed, 1 changed, 0 unchanged" in out
    assert destination.read_text(encoding="utf-8").startswith(
        "# June update\n")


def test_write_changelog_creates_parents(tmp_path):
    old = freeze_file(tmp_path / "before.json", [])
    new = freeze_file(tmp_path / "after.json", [("alpha", "src", "1.0.0")])
    destination = write_changelog(old, new, tmp_path / "a" / "b.md")
    assert "- **alpha** v1.0.0 — from src" in \
        destination.read_text(encoding="utf-8")


def test_empty_libraries(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    report = build_changelog(old, new)
    assert report.summary == {"added": 0, "removed": 0, "changed": 0,
                              "unchanged": 0}
    assert "_No changes._" in report.to_markdown()
