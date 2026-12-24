"""Visual tree of a skill folder or a whole skills library.

``list`` names the skills and ``stats`` measures them; ``tree`` shows
the shape — every skill in a library with a valid/invalid mark, its
version and author when declared, and its supporting files nested
underneath, the way ``tree(1)`` draws a directory::

    skills/
    ├── alpha/  ✓ v1.2.0 by Ada
    │   ├── SKILL.md
    │   └── examples/
    │       └── timing.csv
    └── beta/  ✗ invalid: description is too short ...

``PATH`` is one skill folder (it contains ``SKILL.md``) or a library
directory whose immediate, non-hidden subfolders containing
``SKILL.md`` are its skills, as with ``fmt``/``toc``/``prompt``.
Other entries in a library — stray folders, loose files, hidden
entries — are drawn too, unmarked, because seeing them is usually
why the tree was asked for. A library with no skill folders at all
is an error, like the other library commands.

Ordering is deterministic: folders before files (skills among the
folders), each group sorted case-insensitively with the exact name
as tie-breaker, and ``SKILL.md`` first among a skill's files.
Symlinks are shown as ``name -> target`` and never followed, so a
link loop cannot hang the walk and a link cannot pull an outside
tree into the picture. Caches are excluded entirely, as in
``stats``/``pack``: ``__pycache__``, ``.git``, ``.pytest_cache``,
``.DS_Store``, and ``*.pyc`` files.

``--depth N`` limits how many levels below the root are drawn
(1 = the root's immediate children only); a folder cut off by the
limit is marked with a ``…`` line and ``"truncated": true`` in
JSON. ``--sizes`` annotates files with their size and folders with
the recursive total beneath them (caches excluded, symlinks counted
at link size, never followed) — the totals are the real totals even
when ``--depth`` hides the files inside. Nothing is written.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .stats import _IGNORED_DIRS, _IGNORED_FILES
from .validate import SKILL_FILENAME, validate_skill


def _check_depth(depth: int | None) -> int | None:
    if depth is None:
        return None
    if not isinstance(depth, int) or isinstance(depth, bool) or depth < 1:
        raise SkillpackError(
            f"depth must be a positive integer, got {depth!r}")
    return depth


def _human_bytes(total: int) -> str:
    size = float(total)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return (f"{size:.0f} {unit}" if unit == "B"
                    else f"{size:.1f} {unit}")
        size /= 1024
    return f"{total} B"  # unreachable; keeps type checkers honest


def _is_cache(name: str, *, is_dir: bool) -> bool:
    if is_dir:
        return name in _IGNORED_DIRS
    return name in _IGNORED_FILES or name.endswith(".pyc")


def _subtree_bytes(folder: Path) -> int:
    """Recursive byte total under *folder*, caches excluded.

    Symlinked folders are not followed; a symlinked file counts at
    its own link size, matching ``stats``.
    """
    total = 0
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS]
        for name in filenames:
            if _is_cache(name, is_dir=False):
                continue
            try:
                total += (Path(dirpath) / name).lstat().st_size
            except OSError:
                pass  # vanished mid-walk; skip its size
    return total


@dataclass
class TreeNode:
    """One entry in the tree: a skill, folder, file, or symlink."""

    name: str
    path: str  # root-relative, POSIX separators; "." for the root
    kind: str  # "skill" | "dir" | "file" | "symlink"
    size: int = 0  # file/link size, or recursive total for folders
    target: str | None = None  # symlink target, as written
    valid: bool | None = None  # skills only
    skill_name: str | None = None  # declared frontmatter name
    version: str | None = None
    author: str | None = None
    errors: list[str] = field(default_factory=list)
    truncated: bool = False  # children exist but --depth cut them off
    children: list[TreeNode] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "path": self.path,
            "kind": self.kind,
            "size": self.size,
            "target": self.target,
            "valid": self.valid,
            "skill_name": self.skill_name,
            "version": self.version,
            "author": self.author,
            "errors": list(self.errors),
            "truncated": self.truncated,
            "children": [child.to_dict() for child in self.children],
        }


@dataclass
class TreeReport:
    """The tree for one skill folder or a whole library."""

    path: Path
    kind: str  # "skill" | "library"
    depth: int | None = None
    sizes: bool = False
    root: TreeNode | None = None

    def _walk(self, node: TreeNode):
        yield node
        for child in node.children:
            yield from self._walk(child)

    @property
    def summary(self) -> dict:
        """Counts of what the tree shows (root included as a skill
        when PATH is a single skill folder; folder/file/symlink
        counts cover the entries below the root)."""
        nodes = list(self._walk(self.root)) if self.root else []
        below = nodes[1:]
        skills = [n for n in nodes if n.kind == "skill"]
        return {
            "skills": len(skills),
            "valid": sum(1 for n in skills if n.valid),
            "invalid": sum(1 for n in skills if not n.valid),
            "folders": sum(1 for n in below if n.kind == "dir"),
            "files": sum(1 for n in below if n.kind == "file"),
            "symlinks": sum(1 for n in below if n.kind == "symlink"),
            "bytes": self.root.size if self.root else 0,
        }

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "kind": self.kind,
            "depth": self.depth,
            "sizes": self.sizes,
            "summary": self.summary,
            "tree": self.root.to_dict() if self.root else None,
        }


def _sort_key(entry: os.DirEntry) -> tuple:
    """Folders (and links to folders stay links) before files.

    Symlinks sort with the files: they are leaves here, never
    followed. ``SKILL.md`` leads a skill's files.
    """
    is_dir = entry.is_dir(follow_symlinks=False)
    return (0 if is_dir else 1,
            0 if entry.name == SKILL_FILENAME else 1,
            entry.name.casefold(), entry.name)


def _visible_entries(folder: Path) -> list[os.DirEntry]:
    try:
        with os.scandir(folder) as scan:
            entries = [entry for entry in scan
                       if not _is_cache(
                           entry.name,
                           is_dir=entry.is_dir(follow_symlinks=False))]
    except OSError:
        return []  # unreadable folder: drawn empty, never fatal
    return sorted(entries, key=_sort_key)


def _build_node(folder: Path, *, name: str, relative: str,
                is_skill: bool, level: int, depth: int | None,
                library_root: bool = False) -> TreeNode:
    """Node for the folder at *folder*, children drawn to *depth*.

    *level* is this node's distance below the root (root = 0), so
    children are drawn while ``level < depth``.
    """
    node = TreeNode(name=name, path=relative,
                    kind="skill" if is_skill else "dir",
                    size=_subtree_bytes(folder))
    if is_skill:
        result = validate_skill(folder)
        node.valid = result.ok
        node.skill_name = result.name
        node.version = result.version
        node.author = result.author
        node.errors = list(result.errors)
    entries = _visible_entries(folder)
    if depth is not None and level >= depth:
        node.truncated = bool(entries)
        return node
    for entry in entries:
        child_relative = (entry.name if relative == "."
                          else f"{relative}/{entry.name}")
        if entry.is_symlink():
            try:
                size = entry.stat(follow_symlinks=False).st_size
            except OSError:
                size = 0
            try:
                target = os.readlink(entry.path)
            except OSError:
                target = None
            node.children.append(TreeNode(
                name=entry.name, path=child_relative, kind="symlink",
                size=size, target=target))
        elif entry.is_dir(follow_symlinks=False):
            # Only the library root's immediate, non-hidden folders
            # are skills; a SKILL.md deeper down is just a file.
            child_is_skill = (
                library_root
                and not entry.name.startswith(".")
                and (Path(entry.path) / SKILL_FILENAME).is_file())
            node.children.append(_build_node(
                Path(entry.path), name=entry.name,
                relative=child_relative, is_skill=child_is_skill,
                level=level + 1, depth=depth))
        else:
            try:
                size = entry.stat(follow_symlinks=False).st_size
            except OSError:
                size = 0
            node.children.append(TreeNode(
                name=entry.name, path=child_relative, kind="file",
                size=size))
    return node


def build_tree(path: str | Path = ".", *, depth: int | None = None,
               sizes: bool = False) -> TreeReport:
    """Build the tree for the skill or library at *path*.

    Per-skill problems are reported on that skill (``valid`` false,
    ``errors`` listed) and never stop the rest. A missing path, a
    path that is not a directory, a library with no skill folders,
    or a depth below 1 raises :class:`SkillpackError`.
    """
    _check_depth(depth)
    root = Path(path).expanduser()
    if not root.is_dir():
        raise SkillpackError(f"not a directory: {root}")
    # "." and ".." have no folder name of their own; validation
    # compares the declared name against it, so resolve those.
    effective = root if root.name else root.resolve()
    if (root / SKILL_FILENAME).is_file():
        node = _build_node(effective, name=effective.name,
                           relative=".", is_skill=True, level=0,
                           depth=depth)
        return TreeReport(path=root, kind="skill", depth=depth,
                          sizes=sizes, root=node)
    has_skill = any(
        not child.name.startswith(".")
        and not child.is_symlink()
        and child.is_dir()
        and (child / SKILL_FILENAME).is_file()
        for child in effective.iterdir())
    if not has_skill:
        raise SkillpackError(
            f"no {SKILL_FILENAME} in {root} and no skill folders "
            f"inside it — pass a skill folder or a library directory")
    node = _build_node(effective, name=effective.name,
                       relative=".", is_skill=False, level=0,
                       depth=depth, library_root=True)
    return TreeReport(path=root, kind="library", depth=depth,
                      sizes=sizes, root=node)


def _label(node: TreeNode, *, sizes: bool) -> str:
    if node.kind == "symlink":
        label = f"{node.name} -> {node.target}" if node.target \
            else node.name
    elif node.kind in ("skill", "dir"):
        label = f"{node.name}/"
    else:
        label = node.name
    notes = []
    if node.kind == "skill":
        if node.valid:
            mark = "✓"
            if node.version:
                mark += f" v{node.version}"
            if node.author:
                mark += f" by {node.author}"
            notes.append(mark)
        else:
            first = " ".join(node.errors[0].split()) if node.errors \
                else "invalid"
            notes.append(f"✗ invalid: {first}")
    if sizes:
        notes.append(_human_bytes(node.size))
    if notes:
        label += "  " + "  ".join(f"[{note}]" if note.startswith(("✓", "✗"))
                                  else f"({note})" for note in notes)
    return label


def render_tree(report: TreeReport) -> str:
    """The tree as text: branch lines plus a one-line summary."""
    root = report.root
    if root is None:
        return ""
    lines = [_label(root, sizes=report.sizes)]

    def draw(node: TreeNode, prefix: str) -> None:
        children = node.children
        for index, child in enumerate(children):
            last = index == len(children) - 1
            branch = "└── " if last else "├── "
            lines.append(prefix + branch
                         + _label(child, sizes=report.sizes))
            draw(child, prefix + ("    " if last else "│   "))
        if node.truncated:
            lines.append(prefix + "└── …")

    draw(root, "")
    summary = report.summary
    footer = (f"{summary['skills']} skill(s) "
              f"({summary['valid']} valid, {summary['invalid']} "
              f"invalid), {summary['folders']} folder(s), "
              f"{summary['files']} file(s), "
              f"{summary['symlinks']} symlink(s)")
    if report.sizes:
        footer += f", {_human_bytes(summary['bytes'])} total"
    lines += ["", footer]
    return "\n".join(lines) + "\n"
