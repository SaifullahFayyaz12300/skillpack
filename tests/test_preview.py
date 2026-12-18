"""Tests for ``skillpack preview`` / ``install --dry-run``.

Preview must judge every install source (folder, archive, GitHub)
exactly as install would, while writing nothing: no destination
folder, no target directory creation, no lockfile entry. HTTP is
mocked for the GitHub source, as in test_github.
"""

import io
import json
import tarfile

import pytest

from skillpack import PreviewResult, preview_install
from skillpack.cli import main
from skillpack.core import SkillpackError
from skillpack.lockfile import LOCK_FILENAME
from skillpack.pack import pack_skill

SKILL_MD = """---
name: {name}
description: A useful demo skill for testing purposes.
version: 1.2.3
author: Demo Author
---

# Demo

Do the thing.
"""


def make_tarball(files, root="repo-main"):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for relpath, text in files.items():
            data = text.encode("utf-8")
            info = tarfile.TarInfo(f"{root}/{relpath}")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def test_preview_folder_ready_writes_nothing(make_skill, tmp_path):
    skill = make_skill("demo")
    (skill / "notes.md").write_text("hello\n", encoding="utf-8")
    (skill / "__pycache__").mkdir()
    (skill / "__pycache__" / "x.pyc").write_bytes(b"junk")
    target = tmp_path / "skills"
    preview = preview_install(str(skill), target)
    assert isinstance(preview, PreviewResult)
    assert preview.ready and preview.status == "ready"
    assert preview.source_kind == "folder"
    assert preview.name == "demo"
    assert preview.destination == target / "demo"
    assert [name for name, _ in preview.files] == ["SKILL.md", "notes.md"]
    assert preview.total_size == sum(size for _, size in preview.files)
    assert preview.recorded_source == str(skill.resolve())
    assert not target.exists()  # not even the target dir is created


def test_preview_folder_blocked_when_destination_exists(make_skill, tmp_path):
    skill = make_skill("demo")
    target = tmp_path / "skills"
    (target / "demo").mkdir(parents=True)
    preview = preview_install(str(skill), target)
    assert preview.status == "blocked-exists"
    assert not preview.ready


def test_preview_invalid_skill_reported_not_raised(tmp_path):
    folder = tmp_path / "broken"
    folder.mkdir()
    (folder / "SKILL.md").write_text("no frontmatter\n", encoding="utf-8")
    preview = preview_install(str(folder), tmp_path / "skills")
    assert preview.status == "blocked-invalid"
    assert preview.errors
    assert preview.name == "broken"


def test_preview_same_folder_blocked(make_skill, tmp_path):
    target = tmp_path / "skills"
    skill = target / "demo"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        SKILL_MD.format(name="demo"), encoding="utf-8")
    preview = preview_install(str(skill), target)
    assert preview.status == "blocked-same-folder"


def test_preview_missing_source_raises(tmp_path):
    with pytest.raises(SkillpackError, match="no such skill"):
        preview_install(str(tmp_path / "nope"), tmp_path / "skills")


def test_preview_plain_file_raises(tmp_path):
    plain = tmp_path / "notes.txt"
    plain.write_text("hi\n", encoding="utf-8")
    with pytest.raises(SkillpackError, match="not a skill folder"):
        preview_install(str(plain), tmp_path / "skills")


def test_preview_archive(make_skill, tmp_path):
    skill = make_skill("demo")
    archive = pack_skill(skill, tmp_path / "demo.skillpack.zip")
    target = tmp_path / "skills"
    preview = preview_install(str(archive), target)
    assert preview.source_kind == "archive"
    assert preview.ready and preview.name == "demo"
    assert [name for name, _ in preview.files] == ["SKILL.md"]
    assert preview.recorded_source == str(archive.resolve())
    assert not target.exists()


def test_preview_github_with_mocked_fetch(tmp_path):
    body = make_tarball({
        "skills/demo/SKILL.md": SKILL_MD.format(name="demo"),
        "skills/demo/guide.md": "guide\n",
        "README.md": "repo readme\n",
    })
    seen = []

    def fetch(url):
        seen.append(url)
        return body

    target = tmp_path / "skills"
    preview = preview_install(
        "github:alice/pack/skills/demo@v1", target, fetch=fetch)
    assert preview.source_kind == "github"
    assert preview.ready and preview.name == "demo"
    assert preview.version == "1.2.3"
    assert preview.author == "Demo Author"
    assert [name for name, _ in preview.files] == ["SKILL.md", "guide.md"]
    assert preview.recorded_source == "github:alice/pack/skills/demo@v1"
    assert seen and "alice/pack" in seen[0]
    assert not target.exists()


def test_preview_github_ambiguous_repo_raises(tmp_path):
    body = make_tarball({
        "skills/one/SKILL.md": SKILL_MD.format(name="one"),
        "skills/two/SKILL.md": SKILL_MD.format(name="two"),
    })
    with pytest.raises(SkillpackError, match="contains 2 skills"):
        preview_install("github:alice/pack", tmp_path / "skills",
                        fetch=lambda url: body)


def test_preview_to_dict_is_json_ready(make_skill, tmp_path):
    skill = make_skill("demo")
    data = preview_install(str(skill), tmp_path / "skills").to_dict()
    assert json.loads(json.dumps(data)) == data
    assert data["status"] == "ready" and data["ready"] is True
    assert data["file_count"] == 1


def test_cli_preview_ready_and_files(make_skill, tmp_path, capsys):
    skill = make_skill("demo")
    target = tmp_path / "skills"
    code = main(["preview", str(skill), "--target", str(target), "--files"])
    out = capsys.readouterr().out
    assert code == 0
    assert "verdict: ready" in out
    assert "SKILL.md" in out
    assert not target.exists()


def test_cli_preview_blocked_exits_1(make_skill, tmp_path, capsys):
    skill = make_skill("demo")
    target = tmp_path / "skills"
    (target / "demo").mkdir(parents=True)
    code = main(["preview", str(skill), "--target", str(target), "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 1
    assert data["status"] == "blocked-exists"


def test_cli_install_dry_run_installs_nothing(make_skill, tmp_path, capsys):
    skill = make_skill("demo")
    target = tmp_path / "skills"
    code = main(["install", str(skill), "--target", str(target), "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "dry run: nothing installed" in out
    assert not (target / "demo").exists()
    assert not (target / LOCK_FILENAME).exists()
