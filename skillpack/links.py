"""Inventory and check every Markdown link in a skill or library.

``lint`` flags broken supporting-file links as one quality signal
among many; ``links`` is the dedicated report: every inline link and
image in every Markdown file under a skill folder or a library
directory, classified as

- ``internal`` — a relative path that exists on disk,
- ``broken`` — a relative path that does not exist,
- ``anchor`` — a ``#fragment`` (same file, or after a relative path)
  checked against the target file's headings using GitHub anchor
  rules; a missing heading is ``broken-anchor``,
- ``external`` — ``http(s)://``, ``mailto:`` and other schemes,
  listed but never fetched (no network, ever).

Links inside fenced code blocks and inline code spans are examples,
not links, and are skipped. Reference-style links are resolved
through their ``[label]: target`` definitions in the same file.
Symlinked files/directories are never followed; caches are skipped.
Nothing is written.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .core import SkillpackError
from .stats import _IGNORED_DIRS
from .toc import github_anchor
from .validate import SKILL_FILENAME

_INLINE_RE = re.compile(r"(!?)\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_REF_USE_RE = re.compile(r"(!?)\[([^\]]+)\]\[([^\]]*)\]")
_SHORTCUT_RE = re.compile(r"(?<!!)\[([^\]]+)\](?![\[(])")
_REF_DEF_RE = re.compile(r"^\s{0,3}\[([^\]]+)\]:\s*<?(\S+?)>?(?:\s+\"[^\"]*\")?\s*$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_CODE_SPAN_RE = re.compile(r"`[^`]*`")
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


@dataclass
class LinkEntry:
    source: str  # root-relative POSIX path of the Markdown file
    line: int
    text: str
    target: str
    kind: str  # internal|broken|anchor|broken-anchor|external
    image: bool = False

    def to_dict(self) -> dict:
        return {"source": self.source, "line": self.line,
                "text": self.text, "target": self.target,
                "kind": self.kind, "image": self.image}


@dataclass
class LinksReport:
    path: str
    kind: str  # "skill" | "library"
    links: list[LinkEntry] = field(default_factory=list)

    @property
    def summary(self) -> dict:
        counts = {"internal": 0, "broken": 0, "anchor": 0,
                  "broken-anchor": 0, "external": 0}
        for link in self.links:
            counts[link.kind] += 1
        return {"total": len(self.links), **counts,
                "images": sum(1 for l in self.links if l.image),
                "files": len({l.source for l in self.links})}

    def to_dict(self) -> dict:
        return {"path": self.path, "kind": self.kind,
                "summary": self.summary,
                "links": [l.to_dict() for l in self.links]}


def _anchors_of(path: Path, cache: dict[Path, set[str]]) -> set[str]:
    if path in cache:
        return cache[path]
    anchors: set[str] = set()
    seen: dict[str, int] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        cache[path] = anchors
        return anchors
    in_fence = False
    for line in lines:
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = _HEADING_RE.match(line)
        if m:
            base = github_anchor(m.group(2))
            n = seen.get(base, 0)
            seen[base] = n + 1
            anchors.add(base if n == 0 else f"{base}-{n}")
    cache[path] = anchors
    return anchors


def _classify(root: Path, source_file: Path, target: str,
              cache: dict[Path, set[str]]) -> str:
    if _SCHEME_RE.match(target) or target.startswith("//"):
        return "external"
    split = urlsplit(target)
    frag = unquote(split.fragment)
    rel = unquote(split.path)
    if not rel:  # same-file anchor
        if not frag:
            return "anchor"
        return "anchor" if frag in _anchors_of(source_file, cache) \
            else "broken-anchor"
    dest = (source_file.parent / rel)
    # Normalise without following symlinks in the final component check:
    # existence is judged as written, links are not resolved further.
    if not os.path.lexists(dest):
        return "broken"
    if frag and dest.is_file() and dest.suffix.lower() in (".md", ".markdown"):
        return "anchor" if frag in _anchors_of(dest, cache) \
            else "broken-anchor"
    return "internal"


def _scan_file(root: Path, md: Path, cache) -> list[LinkEntry]:
    try:
        lines = md.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise SkillpackError(f"cannot read {md}: {exc}") from exc
    defs: dict[str, str] = {}
    for line in lines:
        m = _REF_DEF_RE.match(line)
        if m:
            defs[m.group(1).strip().lower()] = m.group(2)
    entries: list[LinkEntry] = []
    rel_source = md.relative_to(root).as_posix()
    in_fence = False
    for lineno, raw in enumerate(lines, 1):
        if raw.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence or _REF_DEF_RE.match(raw):
            continue
        line = _CODE_SPAN_RE.sub("", raw)
        for m in _INLINE_RE.finditer(line):
            target = m.group(3)
            entries.append(LinkEntry(
                rel_source, lineno, m.group(2), target,
                _classify(root, md, target, cache), bool(m.group(1))))
        for m in _REF_USE_RE.finditer(line):
            label = (m.group(3) or m.group(2)).strip().lower()
            if label in defs:
                target = defs[label]
                entries.append(LinkEntry(
                    rel_source, lineno, m.group(2), target,
                    _classify(root, md, target, cache), bool(m.group(1))))
        # Shortcut reference links: [label] with a matching definition,
        # excluding spans already consumed as inline/full references.
        consumed = [m.span() for m in _INLINE_RE.finditer(line)]
        consumed += [m.span() for m in _REF_USE_RE.finditer(line)]
        for m in _SHORTCUT_RE.finditer(line):
            if any(a <= m.start() < b for a, b in consumed):
                continue
            label = m.group(1).strip().lower()
            if label in defs:
                target = defs[label]
                entries.append(LinkEntry(
                    rel_source, lineno, m.group(1), target,
                    _classify(root, md, target, cache), False))
    return entries


def check_links(path: str | Path = ".") -> LinksReport:
    root = Path(path)
    if root.is_symlink() or not root.is_dir():
        raise SkillpackError(f"not a directory: {path}")
    root = root.resolve()
    kind = "skill" if (root / SKILL_FILENAME).is_file() else "library"
    if kind == "library" and not any(
            (child / SKILL_FILENAME).is_file()
            for child in root.iterdir()
            if child.is_dir() and not child.is_symlink()
            and not child.name.startswith(".")):
        raise SkillpackError(f"no skills found in library: {path}")
    cache: dict[Path, set[str]] = {}
    links: list[LinkEntry] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in _IGNORED_DIRS
            and not (Path(dirpath) / d).is_symlink())
        for name in sorted(filenames):
            if Path(name).suffix.lower() not in (".md", ".markdown"):
                continue
            md = Path(dirpath) / name
            if md.is_symlink():
                continue
            links.extend(_scan_file(root, md, cache))
    links.sort(key=lambda l: (l.source, l.line, l.target))
    return LinksReport(path=str(path), kind=kind, links=links)


def render_links(report: LinksReport) -> str:
    s = report.summary
    out = [f"{report.path} ({report.kind}): {s['total']} link(s) in "
           f"{s['files']} file(s) — {s['internal']} internal, "
           f"{s['anchor']} anchor, {s['external']} external, "
           f"{s['broken']} broken, {s['broken-anchor']} broken-anchor"]
    marks = {"internal": "ok  ", "anchor": "ok  ", "external": "ext ",
             "broken": "MISS", "broken-anchor": "MISS"}
    for l in report.links:
        img = " (image)" if l.image else ""
        out.append(f"  {marks[l.kind]} {l.source}:{l.line} "
                   f"[{l.text}]({l.target}){img}")
    return "\n".join(out) + "\n"
