import hashlib
import json
import zipfile

import pytest

from skillpack import DiffResult, FileDiff, FrontmatterChange, diff_skills
from skillpack.cli import main
from skillpack.core import SkillpackError
from skillpack.pack import pack_skill


def write_versioned(folder, version="1.0.0",
                    description="A useful demo skill for testing purposes.",
                    body="# Demo\n\nDo the thing.\n"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\ndescription: {description}\n"
        f"version: {version}\n---\n\n{body}",
        encoding="utf-8")
    return folder


def test_identical_folders(tmp_path, make_skill, capsys):
    left = make_skill("left/demo")
    right = make_skill("right/demo")
    (left / "notes.txt").write_text("same\n", encoding="utf-8")
    (right / "notes.txt").write_text("same\n", encoding="utf-8")

    result = diff_skills(left, right)
    assert isinstance(result, DiffResult)
    assert result.identical
    assert result.files == ()
    assert result.unchanged == ("SKILL.md", "notes.txt")
    assert result.frontmatter_changes == ()

    assert main(["diff", str(left), str(right)]) == 0
    assert "identical:" in capsys.readouterr().out


def test_added_removed_and_changed_text_files(tmp_path, make_skill, capsys):
    left = make_skill("left/demo")
    right = make_skill("right/demo")
    (left / "old.txt").write_text("gone\n", encoding="utf-8")
    (left / "notes.txt").write_text("line one\nline two\n", encoding="utf-8")
    (right / "notes.txt").write_text("line one\nline 2\n", encoding="utf-8")
    (right / "examples").mkdir()
    (right / "examples" / "new.txt").write_text("fresh\n", encoding="utf-8")

    result = diff_skills(left, right)
    assert not result.identical
    assert [f.path for f in result.added] == ["examples/new.txt"]
    assert [f.path for f in result.removed] == ["old.txt"]
    assert [f.path for f in result.changed] == ["notes.txt"]
    assert result.unchanged == ("SKILL.md",)

    changed = result.changed[0]
    assert isinstance(changed, FileDiff)
    assert not changed.binary
    assert "--- a/notes.txt" in changed.diff
    assert "+++ b/notes.txt" in changed.diff
    assert "-line two" in changed.diff
    assert "+line 2" in changed.diff
    assert changed.left_sha256 == hashlib.sha256(
        b"line one\nline two\n").hexdigest()
    # Added/removed text files diff against /dev/null.
    assert "--- /dev/null" in result.added[0].diff
    assert "+fresh" in result.added[0].diff
    assert "+++ /dev/null" in result.removed[0].diff
    assert result.added[0].left_size is None
    assert result.removed[0].right_sha256 is None

    assert main(["diff", str(left), str(right)]) == 1
    out = capsys.readouterr().out
    assert "added: examples/new.txt" in out
    assert "removed: old.txt" in out
    assert "changed: notes.txt" in out
    assert "summary: 1 added, 1 removed, 1 changed, 1 unchanged" in out


def test_frontmatter_changes_called_out(tmp_path, capsys):
    left = write_versioned(tmp_path / "left" / "demo", version="1.0.0")
    right = write_versioned(
        tmp_path / "right" / "demo", version="1.1.0",
        description="A rewritten demo skill that does even more things.")

    result = diff_skills(left, right)
    assert result.frontmatter_changes == (
        FrontmatterChange("version", "1.0.0", "1.1.0"),
        FrontmatterChange(
            "description",
            "A useful demo skill for testing purposes.",
            "A rewritten demo skill that does even more things."),
    )

    assert main(["diff", str(left), str(right)]) == 1
    out = capsys.readouterr().out
    assert "frontmatter:" in out
    assert "  version: 1.0.0 -> 1.1.0" in out
    assert "  description: A useful demo skill" in out


def test_frontmatter_name_change_and_missing_field(tmp_path, make_skill):
    left = make_skill("left/demo")  # no version field
    right = write_versioned(tmp_path / "right" / "renamed", version="2.0.0")

    result = diff_skills(left, right)
    changes = {c.field: c for c in result.frontmatter_changes}
    assert changes["name"] == FrontmatterChange("name", "demo", "renamed")
    assert changes["version"] == FrontmatterChange("version", None, "2.0.0")
    assert "description" not in changes


def test_binary_files_reported_by_size_and_hash(tmp_path, make_skill, capsys):
    left = make_skill("left/demo")
    right = make_skill("right/demo")
    (left / "image.png").write_bytes(b"\x89PNG\x00\x01\x02")
    (right / "image.png").write_bytes(b"\x89PNG\x00\x01\x02\x03\x04")
    (right / "sound.wav").write_bytes(b"RIFF\x00\x00")

    result = diff_skills(left, right)
    changed = result.changed[0]
    assert changed.path == "image.png"
    assert changed.binary
    assert changed.diff is None
    assert (changed.left_size, changed.right_size) == (7, 9)
    assert changed.left_sha256 == hashlib.sha256(
        b"\x89PNG\x00\x01\x02").hexdigest()
    assert result.added[0].binary
    assert result.added[0].diff is None

    assert main(["diff", str(left), str(right)]) == 1
    out = capsys.readouterr().out
    assert "changed: image.png (binary, 7 -> 9 bytes, sha256: " in out


def test_folder_vs_packed_archive_and_archive_vs_archive(tmp_path, make_skill):
    left = make_skill("left/demo")
    (left / "data.txt").write_text("payload\n", encoding="utf-8")
    archive = pack_skill(left, output=tmp_path / "demo.skillpack.zip")

    # A folder and its own archive are identical: the archive's
    # top-level folder is stripped before comparing.
    assert diff_skills(left, archive).identical
    assert diff_skills(archive, left).identical
    assert main(["diff", str(left), str(archive)]) == 0

    right = make_skill("right/demo", body="# Demo\n\nDo the other thing.\n")
    (right / "data.txt").write_text("payload\n", encoding="utf-8")
    other = pack_skill(right, output=tmp_path / "other.skillpack.zip")
    result = diff_skills(archive, other)
    assert [f.path for f in result.changed] == ["SKILL.md"]
    assert main(["diff", str(archive), str(other)]) == 1


def test_json_output(tmp_path, capsys):
    left = write_versioned(tmp_path / "left" / "demo", version="1.0.0")
    right = write_versioned(tmp_path / "right" / "demo", version="1.0.1")
    (right / "extra.txt").write_text("extra\n", encoding="utf-8")

    assert main(["diff", str(left), str(right), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["identical"] is False
    assert payload["left"] == str(left)
    assert payload["summary"] == {
        "added": 1, "removed": 0, "changed": 1, "unchanged": 0}
    assert payload["frontmatter_changes"] == [
        {"field": "version", "left": "1.0.0", "right": "1.0.1"}]
    files = {f["path"]: f for f in payload["files"]}
    assert files["extra.txt"]["status"] == "added"
    assert files["SKILL.md"]["status"] == "changed"
    assert "-version: 1.0.0" in files["SKILL.md"]["diff"]

    assert main(["diff", str(left), str(left), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["identical"] is True


def test_missing_and_wrong_type_paths_are_errors(tmp_path, make_skill, capsys):
    skill = make_skill("demo")
    with pytest.raises(SkillpackError, match="no such skill"):
        diff_skills(skill, tmp_path / "missing")
    assert main(["diff", str(skill), str(tmp_path / "missing")]) == 2
    assert "error:" in capsys.readouterr().err

    plain = tmp_path / "notes.txt"
    plain.write_text("not a skill\n", encoding="utf-8")
    with pytest.raises(SkillpackError, match="not a .zip archive"):
        diff_skills(skill, plain)
    assert main(["diff", str(skill), str(plain)]) == 2


def test_bad_and_unsafe_archives_are_errors(tmp_path, make_skill):
    skill = make_skill("demo")

    not_zip = tmp_path / "nope.skillpack.zip"
    not_zip.write_text("hello", encoding="utf-8")
    with pytest.raises(SkillpackError, match="not a zip"):
        diff_skills(skill, not_zip)
    assert main(["diff", str(skill), str(not_zip)]) == 2

    evil = tmp_path / "evil.skillpack.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("demo/SKILL.md", "x")
        zf.writestr("../evil.txt", "boom")
    with pytest.raises(SkillpackError, match="unsafe path"):
        diff_skills(skill, evil)

    multi = tmp_path / "multi.skillpack.zip"
    with zipfile.ZipFile(multi, "w") as zf:
        zf.writestr("one/SKILL.md", "x")
        zf.writestr("two/SKILL.md", "x")
    with pytest.raises(SkillpackError, match="exactly one top-level"):
        diff_skills(skill, multi)


def test_unified_diff_is_bounded(tmp_path, make_skill):
    left = make_skill("left/demo")
    right = make_skill("right/demo")
    (left / "big.txt").write_text(
        "".join(f"old {i}\n" for i in range(300)), encoding="utf-8")
    (right / "big.txt").write_text(
        "".join(f"new {i}\n" for i in range(300)), encoding="utf-8")

    result = diff_skills(left, right, max_diff_lines=20)
    changed = result.changed[0]
    assert changed.diff_truncated
    lines = changed.diff.splitlines()
    assert len(lines) == 21  # 20 diff lines + truncation marker
    assert "diff truncated" in lines[-1]
    assert "more line(s) not shown" in lines[-1]

    with pytest.raises(SkillpackError, match="at least 1"):
        diff_skills(left, right, max_diff_lines=0)


def test_caches_and_vcs_are_ignored(tmp_path, make_skill):
    left = make_skill("left/demo")
    right = make_skill("right/demo")
    cache = left / "__pycache__"
    cache.mkdir()
    (cache / "x.cpython-312.pyc").write_bytes(b"\x00")
    (left / ".DS_Store").write_bytes(b"junk")
    (right / ".git").mkdir()
    (right / ".git" / "HEAD").write_text("ref: refs/heads/main\n",
                                         encoding="utf-8")
    assert diff_skills(left, right).identical


def test_broken_frontmatter_is_reported_not_fatal(tmp_path, make_skill, capsys):
    left = make_skill("left/demo")
    right = make_skill("right/demo")
    (right / "SKILL.md").write_text("no frontmatter here\n", encoding="utf-8")

    result = diff_skills(left, right)
    assert not result.identical
    assert result.left_frontmatter_error is None
    assert "frontmatter" in result.right_frontmatter_error
    changes = {c.field: c for c in result.frontmatter_changes}
    assert changes["name"].right is None

    assert main(["diff", str(left), str(right)]) == 1
    assert "WARN  right SKILL.md frontmatter:" in capsys.readouterr().out


def test_symlinked_file_is_refused(tmp_path, make_skill):
    left = make_skill("left/demo")
    right = make_skill("right/demo")
    target = tmp_path / "outside.txt"
    target.write_text("outside\n", encoding="utf-8")
    try:
        (right / "link.txt").symlink_to(target)
    except OSError:
        pytest.skip("symlinks not available")
    with pytest.raises(SkillpackError, match="symlink"):
        diff_skills(left, right)


def test_missing_skill_md_is_a_difference(tmp_path, make_skill):
    left = make_skill("left/demo")
    right = tmp_path / "right" / "demo"
    right.mkdir(parents=True)
    (right / "notes.txt").write_text("orphan\n", encoding="utf-8")

    result = diff_skills(left, right)
    assert [f.path for f in result.removed] == ["SKILL.md"]
    assert [f.path for f in result.added] == ["notes.txt"]
    assert {c.field for c in result.frontmatter_changes} == {
        "name", "description"}
