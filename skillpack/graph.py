"""Reference graph of a skills library: ``skillpack graph``.

``list`` names the skills in a directory and ``stats`` measures them;
``graph`` shows how they point at each other. Skills routinely tell
the model to combine with a sibling skill ("see ``credit-saver``",
"[pacing](../pacing/)"), and that web is otherwise invisible: which
skills are hubs everything leans on, which are orphans nothing
mentions and that mention nothing, and whether references loop back
on themselves in a cycle. Read-only: nothing is written or fetched.

What counts as a reference (skill A -> skill B, A != B) is defined
exactly, because prose is full of words that happen to be skill
names:

* The text scanned is A's ``SKILL.md`` *body* (after the frontmatter;
  the whole file when the frontmatter does not parse, as in
  ``show``) plus every supporting ``.md`` file under A (caches/VCS
  excluded as in ``stats``; symlinked directories not followed).
  Frontmatter is not scanned, so a description that name-drops
  another skill creates no edge.
* If B's name is *distinctive* — it contains a hyphen, underscore,
  or digit, as most portable names do (``credit-saver``) — any
  whole-token mention counts: the name delimited by characters
  other than letters, digits, ``-`` and ``_``. That covers plain
  mentions, backticks (`` `credit-saver` ``), and relative links
  (``../credit-saver/``, ``../credit-saver/SKILL.md``), while
  ``my-credit-saver``, ``credit-saver-extra`` and
  ``credit-saver.md`` (a file name) do not count.
* If B's name is a single plain word (``studio``, ``pacing``), a
  bare prose mention does *not* count — those words occur naturally
  in instructions. Only an explicit pointer counts: the name in
  backticks (`` `studio` ``, optionally with a path:
  `` `studio/SKILL.md` ``), a relative link up to the sibling
  folder (``../studio/``), or a path ending in ``studio/SKILL.md``.
* Matching is exact and case-sensitive, and self-references are
  always ignored, so a skill never references itself and never
  forms a one-node cycle.

Broken references are reported only where intent is unambiguous: a
markdown link whose target is exactly a sibling skill folder —
``[text](../missing-skill/)`` or ``[text](../missing-skill/SKILL.md)``
— where no such skill exists in the directory. Backticked
hyphenated names that match no skill are deliberately *not*
reported: in real libraries they are usually style ids, flags,
file names, or terms of art (`` `live-action-look` ``), and no
marker separates those from a mistyped skill name, so reporting
them would be mostly false positives.

Nodes mirror ``audit``/``doctor``: every non-hidden subfolder is a
node named by its folder, invalid ones included with their
validation errors attached rather than skipped. An empty directory
is an empty graph, not an error; a missing directory raises
:class:`~skillpack.core.SkillpackError`, as in ``audit``.

Cycles are found with a deterministic depth-first search (skills
and references visited in name order); each back edge yields one
cycle, listed once, starting from its earliest skill in DFS order.
That reports every loop the search closes without enumerating all
elementary cycles of a dense graph. A cycle is information, not
an error: skills cross-referencing each other is normal library
design (a hub skill and the skills that use it pointing at each
other), so cycles do not fail the report by default — the CLI's
``--strict`` flag gates on them for libraries that want a strict
dependency order. A broken reference, by contrast, is always a
failure: a link to a skill that is not there helps nobody.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .frontmatter import FrontmatterError, parse_frontmatter
from .stats import _IGNORED_DIRS
from .validate import SKILL_FILENAME, validate_skill

# A name made only of letters is a plain English word too easily
# ("studio"); anything with a hyphen/underscore/digit is distinctive
# enough that a whole-token mention is a reference.
_PLAIN_NAME_RE = re.compile(r"^[A-Za-z]+$")

# Markdown link to exactly a sibling skill folder:
# [text](../name/), [text](../name), [text](../../name/SKILL.md),
# with an optional #anchor. Links to a file inside the sibling
# (../name/template.md) are not matched here — that folder may be
# shared assets rather than a skill, so intent is not unambiguous.
_BROKEN_LINK_RE = re.compile(
    r"\]\(\s*(?:\.\./)+"
    r"(?P<name>[a-z][a-z0-9]*(?:-[a-z0-9]+)*)"
    r"/?(?:SKILL\.md)?(?:#[^)\s]*)?\s*\)"
)


def _reference_pattern(name: str) -> re.Pattern:
    """Regex matching a reference to skill *name* (see module docs)."""
    escaped = re.escape(name)
    # Not part of a longer token, and not a file name (name.md);
    # a sentence-ending period still counts ("use credit-saver.").
    tail = r"(?![A-Za-z0-9_-]|\.[A-Za-z0-9])"
    if not _PLAIN_NAME_RE.match(name):
        return re.compile(rf"(?<![A-Za-z0-9_-]){escaped}{tail}")
    return re.compile(
        rf"`{escaped}(?:/[^`\s]*)?`"  # `studio`, `studio/SKILL.md`
        rf"|(?:\.\./)+{escaped}{tail}"  # ../studio/, ../studio
        rf"|(?<![A-Za-z0-9_-]){escaped}/SKILL\.md(?![A-Za-z0-9_-])"
    )


@dataclass
class GraphEdge:
    """One reference: *source* skill mentions *target* skill."""

    source: str
    target: str
    # Files the reference was found in, relative to the library
    # directory (e.g. "alpha/SKILL.md", "alpha/examples/notes.md").
    files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"source": self.source, "target": self.target,
                "files": list(self.files)}


@dataclass
class BrokenReference:
    """A markdown link to a sibling skill folder that does not exist."""

    source: str
    target: str  # the missing folder name the link points at
    files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"source": self.source, "target": self.target,
                "files": list(self.files)}


@dataclass
class SkillNode:
    """One skill in the graph, with its references both ways."""

    name: str
    path: Path
    valid: bool
    errors: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)  # outgoing
    referenced_by: list[str] = field(default_factory=list)  # incoming

    @property
    def outgoing(self) -> int:
        return len(self.references)

    @property
    def incoming(self) -> int:
        return len(self.referenced_by)

    @property
    def orphan(self) -> bool:
        """No references in either direction."""
        return not self.references and not self.referenced_by

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "path": str(self.path),
            "valid": self.valid,
            "errors": list(self.errors),
            "references": list(self.references),
            "referenced_by": list(self.referenced_by),
            "outgoing": self.outgoing,
            "incoming": self.incoming,
            "orphan": self.orphan,
        }


@dataclass
class GraphReport:
    """The reference graph of one skills directory."""

    directory: Path
    skills: list[SkillNode] = field(default_factory=list)
    edges: list[GraphEdge] = field(default_factory=list)
    cycles: list[list[str]] = field(default_factory=list)
    broken_references: list[BrokenReference] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """No broken references (validity is audit's job, cycles are
        normal cross-referencing unless *strict* — see healthy())."""
        return not self.broken_references

    def healthy(self, strict: bool = False) -> bool:
        """True when nothing is broken; *strict* fails on cycles too."""
        return self.ok and not (strict and self.cycles)

    @property
    def orphans(self) -> list[SkillNode]:
        return [s for s in self.skills if s.orphan]

    @property
    def hubs(self) -> list[SkillNode]:
        """The most-referenced skills (all of them, on a tie)."""
        if not self.skills:
            return []
        most = max(s.incoming for s in self.skills)
        if most == 0:
            return []
        return [s for s in self.skills if s.incoming == most]

    @property
    def summary(self) -> dict:
        return {
            "skills": len(self.skills),
            "valid": sum(1 for s in self.skills if s.valid),
            "invalid": sum(1 for s in self.skills if not s.valid),
            "edges": len(self.edges),
            "orphans": len(self.orphans),
            "hubs": [s.name for s in self.hubs],
            "cycles": len(self.cycles),
            "broken_references": len(self.broken_references),
        }

    def to_dict(self) -> dict:
        return {
            "directory": str(self.directory),
            "ok": self.ok,
            "skills": [s.to_dict() for s in self.skills],
            "edges": [e.to_dict() for e in self.edges],
            "orphans": [s.name for s in self.orphans],
            "hubs": [{"name": s.name, "incoming": s.incoming}
                     for s in self.hubs],
            "cycles": [list(cycle) for cycle in self.cycles],
            "broken_references": [b.to_dict()
                                  for b in self.broken_references],
            "summary": self.summary,
        }


def _scannable_files(folder: Path) -> list[Path]:
    """SKILL.md plus supporting .md files under *folder*, sorted.

    Caches/VCS are excluded with the same rules as ``stats``/``show``
    and symlinked directories are not followed, so a link loop
    cannot hang the walk.
    """
    found = []
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS]
        for name in filenames:
            if name.lower().endswith(".md"):
                found.append(Path(dirpath) / name)
    found.sort(key=lambda p: p.relative_to(folder).as_posix())
    return found


def _file_text(path: Path, top_skill_md: bool) -> str:
    """Text to scan in one markdown file; '' when unreadable.

    For the skill's own top-level SKILL.md only the body counts
    (frontmatter is metadata, not instructions); when the
    frontmatter does not parse there is no body to split out, so
    the whole file is scanned, mirroring ``show``. Supporting
    files — including a nested file that happens to be named
    SKILL.md — are scanned whole.
    """
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""  # vanished/unreadable mid-scan; validation reports it
    if top_skill_md:
        try:
            _fields, body = parse_frontmatter(text)
        except FrontmatterError:
            return text
        return body
    return text


def _find_cycles(nodes: list[SkillNode]) -> list[list[str]]:
    """Reference cycles via deterministic DFS; each listed once.

    Skills and their references are visited in name order. Every
    back edge to a skill still on the DFS stack closes one cycle,
    reported as the stack slice from that skill (so ``a -> b -> a``
    is ``["a", "b"]``). Canonical rotations are de-duplicated.
    """
    references = {s.name: s.references for s in nodes}
    state: dict[str, str] = {}  # "visiting" (on stack) or "done"
    cycles: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()

    # Iterative DFS (explicit stack of reference iterators), so a
    # library with a reference chain longer than Python's recursion
    # limit still graphs instead of crashing.
    for node in nodes:
        if node.name in state:
            continue
        path = [node.name]
        state[node.name] = "visiting"
        iterators = [iter(references[node.name])]
        while iterators:
            target = next(iterators[-1], None)
            if target is None:
                state[path.pop()] = "done"
                iterators.pop()
            elif state.get(target) == "visiting":
                cycle = path[path.index(target):]
                rotations = [tuple(cycle[i:] + cycle[:i])
                             for i in range(len(cycle))]
                key = min(rotations)
                if key not in seen:
                    seen.add(key)
                    cycles.append(list(cycle))
            elif target not in state:
                state[target] = "visiting"
                path.append(target)
                iterators.append(iter(references[target]))
    return cycles


def skill_graph(directory: str | Path) -> GraphReport:
    """Build the reference graph of the skills in *directory*.

    Every non-hidden subfolder is a node named by its folder;
    invalid skills are included with their validation errors (as in
    ``audit``) and their markdown is still scanned. Raises
    :class:`~skillpack.core.SkillpackError` when *directory* is not
    a directory; an empty directory is an empty, healthy graph.
    """
    root = Path(directory).expanduser()
    if not root.is_dir():
        raise SkillpackError(f"not a directory: {root}")

    folders = [child for child in sorted(root.iterdir(), key=lambda p: p.name)
               if child.is_dir() and not child.name.startswith(".")]
    names = [folder.name for folder in folders]
    patterns = {name: _reference_pattern(name) for name in names}

    nodes: dict[str, SkillNode] = {}
    for folder in folders:
        result = validate_skill(folder)
        nodes[folder.name] = SkillNode(
            name=folder.name, path=folder, valid=result.ok,
            errors=list(result.errors))

    edge_files: dict[tuple[str, str], list[str]] = {}
    broken_files: dict[tuple[str, str], list[str]] = {}
    for folder in folders:
        source = folder.name
        for path in _scannable_files(folder):
            # The top-level SKILL.md is the only file whose
            # frontmatter is excluded; _file_text needs to know it
            # is top-level, which the relative path tells us.
            relative = path.relative_to(root).as_posix()
            text = _file_text(
                path,
                top_skill_md=path.parent == folder
                and path.name == SKILL_FILENAME)
            if not text:
                continue
            for target in names:
                if target == source or target not in text:
                    continue
                if patterns[target].search(text):
                    edge_files.setdefault((source, target), []).append(relative)
            for match in _BROKEN_LINK_RE.finditer(text):
                target = match.group("name")
                if target not in nodes and target != source:
                    broken_files.setdefault(
                        (source, target), []).append(relative)

    edges = [GraphEdge(source=source, target=target, files=files)
             for (source, target), files in sorted(edge_files.items())]
    for edge in edges:
        nodes[edge.source].references.append(edge.target)
        nodes[edge.target].referenced_by.append(edge.source)
    skills = [nodes[name] for name in names]
    for node in skills:
        node.references.sort()
        node.referenced_by.sort()
    broken = [BrokenReference(source=source, target=target, files=files)
              for (source, target), files in sorted(broken_files.items())]
    return GraphReport(
        directory=root, skills=skills, edges=edges,
        cycles=_find_cycles(skills), broken_references=broken)
