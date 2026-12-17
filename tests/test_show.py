"""Tests for `skillpack show` (show.show_skill + CLI)."""

import json
import shutil

import pytest

from skillpack import SkillDetail, show_skill as exported_show_skill
from skillpack.cli import main
from skillpack.core import SkillpackError
from skillpack.lockfile import record_install
from skillpack.show import show_skill

BODY = "# Demo\n\nDo the thing carefully.\n"


def _install(make_skill, tmp_path, name="demo", record=True, **kwargs):
    src = make_skill(name, **kwargs)
    target = tmp_path / "skills"
    target.mkdir(exist_ok=True)
    shutil.copytree(src, target / name)
    if record:
        record_install(target, name, f"github:alice/pack/skills/{name}",
                       version="1.0.0")
    return target


def _rich_skill(tmp_path, name="demo"):
    """Installed skill with version/author and supporting files."""
    target = tmp_path / "skills"
    folder = target / name
    (folder / "examples").mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\n"
        f"name: {name}\n"
        "description: A useful demo skill for testing purposes.\n"
        "version: 1.2.0\n"
        "author: Ada\n"
        "---\n\n" + BODY)
    (folder / "examples" / "timing.csv").write_text("a,b\n1,2\n")
    (folder / "notes.txt").write_text("hello")
    # Caches must not be listed or counted, as in stats/pack.
    (folder / "__pycache__").mkdir()
    (folder / "__pycache__" / "x.pyc").write_bytes(b"\x00" * 50)
    (folder / ".DS_Store").write_bytes(b"\x00" * 10)
    return target, folder


def test_show_recorded_skill(make_skill, tmp_path):
    target = _install(make_skill, tmp_path)
    detail = show_skill("demo", target)
    assert isinstance(detail, SkillDetail)
    assert exported_show_skill is show_skill
    assert detail.name == "demo"
    assert detail.path == target / "demo"
    assert detail.description == "A useful demo skill for testing purposes."
    assert detail.version is None and detail.author is None
    assert detail.frontmatter_name == "demo"
    assert detail.ok and detail.errors == [] and detail.warnings == []
    assert detail.recorded
    assert detail.source == "github:alice/pack/skills/demo"
    assert detail.installed_version == "1.0.0"
    assert detail.installed_at  # recorded timestamp is surfaced
    assert detail.file_count == 1 and detail.supporting_files == 0
    text = (target / "demo" / "SKILL.md").read_text()
    assert detail.bytes == len(text.encode())
    assert detail.skill_md_lines == len(text.splitlines())
    assert detail.skill_md_words == len(text.split())
    # parse_frontmatter body: no trailing newline.
    assert detail.body == "# Demo\n\nDo the thing."


def test_show_unrecorded_skill(make_skill, tmp_path, capsys):
    target = _install(make_skill, tmp_path, record=False)
    detail = show_skill("demo", target)
    assert detail.recorded is False
    assert detail.source is None
    assert detail.installed_version is None
    assert detail.installed_at is None
    assert main(["show", "demo", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "source: unrecorded" in out
    assert "validation: valid" in out


def test_show_version_author_files_and_sizes(tmp_path, capsys):
    target, folder = _rich_skill(tmp_path)
    record_install(target, "demo", "/elsewhere/demo", version="1.0.0")
    detail = show_skill("demo", target)
    assert detail.version == "1.2.0" and detail.author == "Ada"
    # Current version and installed version are kept distinct.
    assert detail.installed_version == "1.0.0"
    paths = [f.path for f in detail.files]
    assert paths == ["SKILL.md", "examples/timing.csv", "notes.txt"]
    sizes = {f.path: f.bytes for f in detail.files}
    assert sizes["notes.txt"] == 5
    assert detail.file_count == 3 and detail.supporting_files == 2
    assert detail.bytes == sum(sizes.values())
    assert main(["show", "demo", "--target", str(target), "--files"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("demo v1.2.0 by Ada")
    assert "source: /elsewhere/demo (installed v1.0.0 at " in out
    assert "    examples/timing.csv  (8 bytes)" in out
    assert "__pycache__" not in out and ".DS_Store" not in out


def test_show_invalid_skill_still_shown_with_errors(tmp_path, capsys):
    target = tmp_path / "skills"
    folder = target / "broken"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: other\ndescription: short\nversion: banana\n---\n\n"
        "See [missing](nope.txt).\n")
    detail = show_skill("broken", target)
    assert detail.ok is False
    assert detail.name == "broken"
    assert detail.frontmatter_name == "other"
    # Too-short description is still surfaced next to its error.
    assert detail.description == "short"
    assert any("does not match folder name" in e for e in detail.errors)
    assert any("too short" in e for e in detail.errors)
    assert any("broken relative reference" in e for e in detail.errors)
    assert any("not MAJOR.MINOR.PATCH" in w for w in detail.warnings)
    # Shown successfully: exit 0 even though the skill is invalid.
    assert main(["show", "broken", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "validation: INVALID" in out
    assert "error: name 'other' does not match folder name 'broken'" in out
    assert "warning: version 'banana'" in out


def test_show_unparseable_frontmatter_body_is_whole_file(tmp_path):
    target = tmp_path / "skills"
    folder = target / "broken"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("no frontmatter at all\n")
    detail = show_skill("broken", target)
    assert detail.ok is False
    assert detail.description is None and detail.fields == {}
    assert detail.body == "no frontmatter at all\n"


def test_show_missing_skill(make_skill, tmp_path, capsys):
    target = _install(make_skill, tmp_path)
    with pytest.raises(SkillpackError, match="no installed skill 'nope'"):
        show_skill("nope", target)
    assert main(["show", "nope", "--target", str(target)]) == 1
    assert "no installed skill 'nope'" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["../demo", "a/b", ".", "..", "",
                                 "/etc/passwd", "demo/.."])
def test_show_refuses_paths(make_skill, tmp_path, bad):
    target = _install(make_skill, tmp_path)
    with pytest.raises(SkillpackError, match="not a skill name"):
        show_skill(bad, target)


def test_show_refuses_symlink(make_skill, tmp_path, capsys):
    src = make_skill("demo")
    target = tmp_path / "skills"
    target.mkdir()
    (target / "demo").symlink_to(src, target_is_directory=True)
    with pytest.raises(SkillpackError, match="symlink"):
        show_skill("demo", target)
    assert main(["show", "demo", "--target", str(target)]) == 1
    assert "symlink" in capsys.readouterr().err


def test_show_refuses_folder_without_skill_md(tmp_path, capsys):
    target = tmp_path / "skills"
    (target / "notes").mkdir(parents=True)
    (target / "notes" / "readme.txt").write_text("keep me")
    with pytest.raises(SkillpackError, match="not a skill"):
        show_skill("notes", target)
    assert main(["show", "notes", "--target", str(target)]) == 1
    assert "has no SKILL.md" in capsys.readouterr().err


def test_show_json_shape(make_skill, tmp_path, capsys):
    target = _install(make_skill, tmp_path)
    assert main(["show", "demo", "--target", str(target), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["name"] == "demo"
    assert report["path"] == str(target / "demo")
    assert report["description"] == \
        "A useful demo skill for testing purposes."
    assert report["version"] is None and report["author"] is None
    assert report["frontmatter_name"] == "demo"
    assert report["fields"]["name"] == "demo"
    assert report["recorded"] is True
    assert report["source"] == "github:alice/pack/skills/demo"
    assert report["installed_version"] == "1.0.0"
    assert report["installed_at"]
    assert report["ok"] is True
    assert report["errors"] == [] and report["warnings"] == []
    assert report["file_count"] == 1 and report["supporting_files"] == 0
    assert report["bytes"] > 0
    assert report["skill_md_lines"] > 0 and report["skill_md_words"] > 0
    # File list and body are opt-in.
    assert "files" not in report and "body" not in report


def test_show_json_with_files_and_body(tmp_path, capsys):
    target, _folder = _rich_skill(tmp_path)
    assert main(["show", "demo", "--target", str(target),
                 "--json", "--files", "--body"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["recorded"] is False and report["source"] is None
    assert [f["path"] for f in report["files"]] == [
        "SKILL.md", "examples/timing.csv", "notes.txt"]
    assert all(isinstance(f["bytes"], int) for f in report["files"])
    assert report["body"] == BODY.rstrip("\n")
    # Library to_dict mirrors the same opt-ins.
    detail = show_skill("demo", target)
    assert "files" not in detail.to_dict()
    assert detail.to_dict(include_files=True)["files"][0]["path"] == "SKILL.md"
    assert detail.to_dict(include_body=True)["body"] == BODY.rstrip("\n")


def test_show_body_flag_prints_body_not_frontmatter(tmp_path, capsys):
    target, _folder = _rich_skill(tmp_path)
    assert main(["show", "demo", "--target", str(target), "--body"]) == 0
    out = capsys.readouterr().out
    assert "body:\n# Demo\n\nDo the thing carefully.\n" in out
    assert "description: A useful" not in out
    # Without --body the instruction text stays out of the summary.
    assert main(["show", "demo", "--target", str(target)]) == 0
    assert "Do the thing carefully" not in capsys.readouterr().out


def test_show_cli_human_output(make_skill, tmp_path, capsys):
    target = _install(make_skill, tmp_path)
    assert main(["show", "demo", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("demo\n")
    assert "  A useful demo skill for testing purposes.\n" in out
    assert f"  path: {target / 'demo'}\n" in out
    assert "  source: github:alice/pack/skills/demo (installed v1.0.0 at " in out
    assert "  validation: valid\n" in out
    assert "  files: 1 file(s) (0 supporting), " in out
    assert "SKILL.md " in out and "word(s)" in out
