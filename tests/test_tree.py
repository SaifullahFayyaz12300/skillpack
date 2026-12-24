"""Tests for ``skillpack tree`` visual library tree (0.39.0).

One skill folder or a whole library drawn as a branch tree: skills
marked valid/invalid with version/author, supporting files nested,
folders before files in deterministic order, symlinks shown but
never followed, caches excluded, --depth truncation, --sizes
totals, --json equivalence, exit codes, completion from the parser.
"""

import json
import os

import pytest

from skillpack import (SUPPORTED_SHELLS, SkillpackError, build_tree,
                       generate_completion, render_tree)
from skillpack.cli import build_parser, main


def write_skill(folder, *, name=None, version=None, author=None,
                description="Use when demoing things well."):
    folder.mkdir(parents=True, exist_ok=True)
    lines = ["---", f"name: {name or folder.name}",
             f"description: {description}"]
    if version:
        lines.append(f"version: {version}")
    if author:
        lines.append(f"author: {author}")
    lines += ["---", "", "# Demo", "", "Do the thing carefully.", ""]
    (folder / "SKILL.md").write_text("\n".join(lines), encoding="utf-8")
    return folder


def library(tmp_path):
    root = tmp_path / "skills"
    write_skill(root / "alpha", version="1.2.0", author="Ada")
    (root / "alpha" / "examples").mkdir()
    (root / "alpha" / "examples" / "timing.csv").write_text(
        "a,b\n", encoding="utf-8")
    (root / "alpha" / "notes.md").write_text("notes\n", encoding="utf-8")
    write_skill(root / "beta", description="Too short.")
    return root


def test_library_tree_marks_and_nesting(tmp_path):
    report = build_tree(library(tmp_path))
    text = render_tree(report)
    assert report.kind == "library"
    assert "skills/" in text
    assert "alpha/  [✓ v1.2.0 by Ada]" in text
    assert "beta/  [✗ invalid:" in text
    assert "description is too short" in text
    assert "timing.csv" in text
    assert "2 skill(s) (1 valid, 1 invalid)" in text
    assert report.summary["invalid"] == 1


def test_single_skill_root(tmp_path):
    folder = write_skill(tmp_path / "alpha", version="0.1.0")
    (folder / "extra.md").write_text("x\n", encoding="utf-8")
    report = build_tree(folder)
    assert report.kind == "skill"
    assert report.root.kind == "skill"
    assert report.root.valid is True
    assert report.root.version == "0.1.0"
    text = render_tree(report)
    assert text.splitlines()[0] == "alpha/  [✓ v0.1.0]"
    assert "1 skill(s) (1 valid, 0 invalid)" in text


def test_invalid_single_skill_still_drawn(tmp_path):
    folder = write_skill(tmp_path / "alpha", description="Short.")
    report = build_tree(folder)
    assert report.root.valid is False
    assert report.root.errors
    assert "✗ invalid:" in render_tree(report)


def test_version_and_author_omitted_when_absent(tmp_path):
    report = build_tree(write_skill(tmp_path / "alpha"))
    assert report.root.version is None
    assert report.root.author is None
    assert render_tree(report).splitlines()[0] == "alpha/  [✓]"


def test_folders_before_files_and_skill_md_first(tmp_path):
    folder = write_skill(tmp_path / "alpha")
    (folder / "aaa.md").write_text("a\n", encoding="utf-8")
    (folder / "zzz").mkdir()
    (folder / "zzz" / "deep.md").write_text("d\n", encoding="utf-8")
    names = [child.name for child in build_tree(folder).root.children]
    assert names == ["zzz", "SKILL.md", "aaa.md"]


def test_deterministic_case_insensitive_order(tmp_path):
    root = tmp_path / "skills"
    for name in ("Charlie", "alpha", "Bravo"):
        write_skill(root / name.lower(), name=name.lower())
    (root / "README.md").write_text("hi\n", encoding="utf-8")
    (root / "aaa.txt").write_text("hi\n", encoding="utf-8")
    names = [child.name for child in build_tree(root).root.children]
    assert names == ["alpha", "bravo", "charlie", "aaa.txt", "README.md"]


def test_stray_entries_shown_unmarked(tmp_path):
    root = library(tmp_path)
    (root / "stray").mkdir()
    (root / "stray" / "junk.txt").write_text("j\n", encoding="utf-8")
    (root / "loose.md").write_text("l\n", encoding="utf-8")
    report = build_tree(root)
    kinds = {child.name: child.kind for child in report.root.children}
    assert kinds["stray"] == "dir"
    assert kinds["loose.md"] == "file"
    assert "junk.txt" in render_tree(report)
    assert report.summary["skills"] == 2


def test_nested_skill_md_is_not_a_skill(tmp_path):
    folder = write_skill(tmp_path / "alpha")
    write_skill(folder / "inner")
    report = build_tree(folder)
    inner = report.root.children[0]
    assert inner.name == "inner"
    assert inner.kind == "dir"
    assert report.summary["skills"] == 1


def test_hidden_skill_folder_not_counted(tmp_path):
    root = library(tmp_path)
    write_skill(root / ".hidden")
    report = build_tree(root)
    kinds = {child.name: child.kind for child in report.root.children}
    assert kinds[".hidden"] == "dir"
    assert report.summary["skills"] == 2


def test_caches_excluded(tmp_path):
    folder = write_skill(tmp_path / "alpha")
    for cache in ("__pycache__", ".git", ".pytest_cache"):
        (folder / cache).mkdir()
        (folder / cache / "blob").write_text("b\n", encoding="utf-8")
    (folder / ".DS_Store").write_text("b\n", encoding="utf-8")
    (folder / "mod.pyc").write_bytes(b"\x00")
    text = render_tree(build_tree(folder))
    for name in ("__pycache__", ".git", ".pytest_cache",
                 ".DS_Store", "mod.pyc", "blob"):
        assert name not in text


def test_depth_limits_levels_and_marks_truncation(tmp_path):
    root = library(tmp_path)
    report = build_tree(root, depth=1)
    alpha = report.root.children[0]
    assert alpha.children == []
    assert alpha.truncated is True
    text = render_tree(report)
    assert "…" in text
    assert "timing.csv" not in text
    deep = build_tree(root, depth=3)
    assert "timing.csv" in render_tree(deep)
    assert not any(node.truncated
                   for node in deep.root.children)


def test_depth_must_be_positive(tmp_path):
    folder = write_skill(tmp_path / "alpha")
    for bad in (0, -1, True, "2"):
        with pytest.raises(SkillpackError):
            build_tree(folder, depth=bad)


def test_sizes_annotate_files_and_folder_totals(tmp_path):
    folder = write_skill(tmp_path / "alpha")
    (folder / "data.bin").write_bytes(b"x" * 2048)
    report = build_tree(folder, sizes=True)
    text = render_tree(report)
    assert "data.bin  (2.0 KiB)" in text
    skill_bytes = (folder / "SKILL.md").stat().st_size
    assert report.root.size == skill_bytes + 2048
    assert "total" in text.splitlines()[-1]
    plain = render_tree(build_tree(folder))
    assert "KiB" not in plain


def test_sizes_are_real_totals_under_depth_limit(tmp_path):
    root = library(tmp_path)
    full = build_tree(root, sizes=True)
    shallow = build_tree(root, sizes=True, depth=1)
    assert shallow.root.size == full.root.size
    assert shallow.summary["bytes"] == full.summary["bytes"]


@pytest.mark.skipif(not hasattr(os, "symlink"),
                    reason="platform without symlinks")
def test_symlinks_shown_not_followed(tmp_path):
    folder = write_skill(tmp_path / "alpha")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("s\n", encoding="utf-8")
    (folder / "link-dir").symlink_to(outside, target_is_directory=True)
    (folder / "link-file").symlink_to(outside / "secret.md")
    (folder / "broken").symlink_to(tmp_path / "gone")
    report = build_tree(folder)
    kinds = {child.name: child.kind for child in report.root.children}
    assert kinds["link-dir"] == "symlink"
    assert kinds["link-file"] == "symlink"
    assert kinds["broken"] == "symlink"
    text = render_tree(report)
    assert "link-dir -> " in text
    assert "── secret.md" not in text  # target named, not walked
    assert report.summary["symlinks"] == 3


def test_json_shape_and_equivalence(tmp_path):
    root = library(tmp_path)
    data = build_tree(root, depth=2, sizes=True).to_dict()
    assert data["kind"] == "library"
    assert data["depth"] == 2
    assert data["sizes"] is True
    assert data["summary"]["skills"] == 2
    alpha = data["tree"]["children"][0]
    assert alpha["name"] == "alpha"
    assert alpha["kind"] == "skill"
    assert alpha["valid"] is True
    assert alpha["version"] == "1.2.0"
    assert alpha["author"] == "Ada"
    assert alpha["path"] == "alpha"
    assert {c["path"] for c in alpha["children"]} == {
        "alpha/SKILL.md", "alpha/notes.md", "alpha/examples"}
    examples = [c for c in alpha["children"]
                if c["name"] == "examples"][0]
    assert examples["truncated"] is True
    beta = data["tree"]["children"][1]
    assert beta["valid"] is False
    assert beta["errors"]
    json.dumps(data)  # fully serialisable


def test_bad_paths_raise(tmp_path):
    with pytest.raises(SkillpackError):
        build_tree(tmp_path / "missing")
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "readme.md").write_text("hi\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_tree(plain)
    a_file = tmp_path / "file.md"
    a_file.write_text("hi\n", encoding="utf-8")
    with pytest.raises(SkillpackError):
        build_tree(a_file)


def test_cli_exit_codes(tmp_path, capsys):
    root = library(tmp_path)
    assert main(["tree", str(root)]) == 1  # beta is invalid
    out = capsys.readouterr().out
    assert "alpha/" in out and "beta/" in out
    assert main(["tree", str(root / "alpha")]) == 0
    capsys.readouterr()
    assert main(["tree", str(tmp_path / "missing")]) == 1
    assert "error:" in capsys.readouterr().err
    assert main(["tree", str(root), "--depth", "0"]) == 1
    capsys.readouterr()


def test_cli_json_depth_sizes_and_default_path(tmp_path, capsys,
                                               monkeypatch):
    root = library(tmp_path)
    assert main(["tree", str(root), "--json", "--depth", "1",
                 "--sizes"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["invalid"] == 1
    assert data["tree"]["children"][0]["truncated"] is True
    monkeypatch.chdir(root / "alpha")
    assert main(["tree"]) == 0
    assert "alpha/" in capsys.readouterr().out


def test_completion_includes_tree():
    for shell in SUPPORTED_SHELLS:
        script = generate_completion(shell, build_parser())
        assert "tree" in script
        assert "depth" in script
        assert "sizes" in script
