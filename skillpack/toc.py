"""Generate a Markdown table of contents for a skill's ``SKILL.md``.

Long instruction files are hard to navigate — for the human
maintaining the skill and for anyone reading it on GitHub. ``toc``
reads the ATX headings (``##`` … ``######``) in one skill folder,
or in every skill of a library directory, and renders them as a
nested Markdown list of anchor links::

    - [Workflow](#workflow)
      - [Step one](#step-one)
    - [Rules](#rules)

Anchors follow GitHub's slug rules: lowercase, punctuation
stripped (hyphens and underscores kept), spaces become hyphens,
and a heading repeated in the document is suffixed ``-1``,
``-2``, … in document order. Anchor numbering counts *every*
heading in the file — the H1 title and headings deeper than
``--max-depth`` included — because that is how GitHub numbers
them, so a TOC link never points at the wrong twin. Inline
formatting in a heading (links, code spans, emphasis, HTML tags)
is reduced to its plain text for both the label and the anchor.
Headings inside fenced code blocks (``` or ~~~), inside the
frontmatter, inside an existing TOC block, or indented as code
are not headings and are skipped. The H1 title itself is not
listed — the TOC sits under it — so entries run from H2 down to
``--max-depth`` (default 3, at most 6).

By default the TOC is only printed and nothing is written.
``--write`` puts it into ``SKILL.md`` between marker comments::

    <!-- skillpack:toc -->
    - [Workflow](#workflow)
    <!-- /skillpack:toc -->

An existing marker pair has its contents replaced (so re-running
after editing headings refreshes the TOC and is idempotent; an
already-current file is not rewritten). With no markers, the
block is created after the H1 title — after the frontmatter, or
at the top of the file, when there is no H1. A lone, duplicated,
or reversed marker is an error for that skill and its file is
left untouched, as is a skill that would need writing through a
symlinked folder or ``SKILL.md``; one bad skill never stops the
rest of a library. Writes are atomic (temporary file in the same
folder, then rename, keeping the file's permissions) and keep
the file's existing line-ending style. A skill whose frontmatter
does not parse still gets a TOC — only its headings matter here —
and a skill with no headings in range simply has an empty TOC.

``PATH`` is one skill folder (it contains ``SKILL.md``) or a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills, as with ``fmt``/``readme``.
"""

from __future__ import annotations

import os
import re
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .frontmatter import FrontmatterError, parse_frontmatter, text_field
from .validate import SKILL_FILENAME

TOC_START = "<!-- skillpack:toc -->"
TOC_END = "<!-- /skillpack:toc -->"
DEFAULT_TOC_MAX_DEPTH = 3

_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*))?$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
# Inline Markdown reduced to plain text for labels/anchors.
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_REF_LINK_RE = re.compile(r"\[([^\]]*)\]\[[^\]]*\]")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_EMPHASIS_RE = re.compile(r"(\*\*|__|~~|\*|_)(.+?)\1")


def _check_max_depth(max_depth: int) -> int:
    if not isinstance(max_depth, int) or isinstance(max_depth, bool) \
            or not 1 <= max_depth <= 6:
        raise SkillpackError(
            f"max depth must be between 1 and 6, got {max_depth!r}")
    return max_depth


def _plain_text(heading: str) -> str:
    """A heading's inline Markdown reduced to its plain text."""
    text = heading.strip()
    # Closing ATX hashes: "## Title ##" (a space must precede them).
    text = re.sub(r"[ \t]+#+[ \t]*$", "", text)
    text = _IMAGE_RE.sub(r"\1", text)
    text = _LINK_RE.sub(r"\1", text)
    text = _REF_LINK_RE.sub(r"\1", text)
    text = _HTML_TAG_RE.sub("", text)
    text = text.replace("`", "")
    previous = None
    while previous != text:  # nested emphasis: **_both_**
        previous = text
        text = _EMPHASIS_RE.sub(r"\2", text)
    return " ".join(text.split())


def github_anchor(text: str) -> str:
    """The GitHub anchor slug for one heading's plain text.

    Lowercase, drop everything that is not a word character,
    hyphen, or space, then turn each space into a hyphen — so
    ``"What's new?"`` becomes ``whats-new`` and ``"C++ & Rust"``
    becomes ``c--rust``, exactly as GitHub renders them. This is
    the base slug; duplicate headings are suffixed by
    :func:`extract_headings`, which sees the whole document.
    """
    slug = re.sub(r"[^\w\- ]", "", text.lower())
    return slug.replace(" ", "-")


@dataclass
class TocEntry:
    """One heading listed in a table of contents."""

    level: int
    text: str
    anchor: str
    line: int  # 1-based line of the heading in SKILL.md

    def to_dict(self) -> dict:
        return {"level": self.level, "text": self.text,
                "anchor": self.anchor, "line": self.line}


def _body_start(lines: list[str]) -> int:
    """Index of the first body line, skipping closed frontmatter.

    Frontmatter only counts when the file opens with ``---`` and a
    later line closes it; an unclosed block is treated as body, so
    a broken skill still gets a TOC from its headings.
    """
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                return index + 1
    return 0


def _scan_headings(lines: list[str]) -> list[tuple[int, str, int]]:
    """Every (level, plain text, 1-based line) heading in *lines*.

    Skips frontmatter, fenced code blocks, and any existing TOC
    marker block. All levels are returned: anchor numbering and
    the H1 position need the whole document, filtering to the
    listed range happens in :func:`extract_headings`.
    """
    headings: list[tuple[int, str, int]] = []
    fence_char = ""
    fence_len = 0
    in_toc = False
    for index in range(_body_start(lines), len(lines)):
        line = lines[index]
        stripped = line.strip()
        if fence_char:
            match = _FENCE_RE.match(line)
            if match and match.group(1)[0] == fence_char \
                    and len(match.group(1)) >= fence_len \
                    and not match.group(2).strip():
                fence_char = ""
            continue
        if stripped == TOC_START:
            in_toc = True
            continue
        if stripped == TOC_END:
            in_toc = False
            continue
        if in_toc:
            continue
        match = _FENCE_RE.match(line)
        # A backtick fence's info string may not contain backticks;
        # such a line is a paragraph with code spans, not a fence.
        if match and not (match.group(1)[0] == "`"
                          and "`" in match.group(2)):
            fence_char = match.group(1)[0]
            fence_len = len(match.group(1))
            continue
        match = _HEADING_RE.match(line)
        if match and match.group(2) and match.group(2).strip():
            text = _plain_text(match.group(2))
            if text:
                headings.append((len(match.group(1)), text, index + 1))
    return headings


def extract_headings(text: str, *,
                     max_depth: int = DEFAULT_TOC_MAX_DEPTH
                     ) -> list[TocEntry]:
    """The TOC entries for one ``SKILL.md`` file's *text*.

    Entries are the H2…``max_depth`` headings in document order,
    each with its GitHub anchor (duplicate headings suffixed
    ``-1``, ``-2``, … counting every heading in the file, the H1
    and deeper-than-``max_depth`` ones included).
    """
    _check_max_depth(max_depth)
    entries: list[TocEntry] = []
    used: set[str] = set()
    counts: dict[str, int] = {}
    for level, heading, line in _scan_headings(text.splitlines()):
        base = github_anchor(heading)
        anchor = base
        suffix = counts.get(base, 0)
        while anchor in used:
            suffix += 1
            anchor = f"{base}-{suffix}"
        counts[base] = suffix
        used.add(anchor)
        if 2 <= level <= max_depth:
            entries.append(TocEntry(level=level, text=heading,
                                    anchor=anchor, line=line))
    return entries


def render_toc(entries: list[TocEntry]) -> str:
    """Entries as a nested Markdown list ("" when there are none)."""
    lines = []
    for entry in entries:
        label = entry.text.replace("[", "\\[").replace("]", "\\]")
        lines.append(f"{'  ' * (entry.level - 2)}- "
                     f"[{label}](#{entry.anchor})")
    return "\n".join(lines) + "\n" if lines else ""


def _marker_positions(lines: list[str]) -> tuple[int | None, int | None]:
    """(start, end) marker line indexes, or (None, None) if absent.

    Raises :class:`SkillpackError` for a lone, duplicated, or
    reversed marker — guessing would risk deleting body text.
    Markers inside fenced code blocks are examples, not markers.
    """
    starts: list[int] = []
    ends: list[int] = []
    fence_char = ""
    fence_len = 0
    for index in range(_body_start(lines), len(lines)):
        line = lines[index]
        match = _FENCE_RE.match(line)
        if fence_char:
            if match and match.group(1)[0] == fence_char \
                    and len(match.group(1)) >= fence_len \
                    and not match.group(2).strip():
                fence_char = ""
            continue
        if match and not (match.group(1)[0] == "`"
                          and "`" in match.group(2)):
            fence_char = match.group(1)[0]
            fence_len = len(match.group(1))
            continue
        if line.strip() == TOC_START:
            starts.append(index)
        elif line.strip() == TOC_END:
            ends.append(index)
    if not starts and not ends:
        return None, None
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        raise SkillpackError(
            f"malformed TOC markers: expected one '{TOC_START}' "
            f"line before one '{TOC_END}' line — fix the markers "
            "by hand; the file is left untouched")
    return starts[0], ends[0]


def insert_toc(text: str, *,
               max_depth: int = DEFAULT_TOC_MAX_DEPTH) -> str:
    """*text* with its TOC block inserted or refreshed.

    Replaces the contents of an existing marker pair, or creates
    the block after the H1 title (after the frontmatter, or at
    the top, when there is no H1). Idempotent: applying it to its
    own output changes nothing. Raises :class:`SkillpackError`
    for malformed markers. Line endings follow the file's
    existing style; a missing final newline stays missing unless
    the block lands at the very end.
    """
    _check_max_depth(max_depth)
    newline = "\r\n" if text.count("\r\n") > text.count("\n") // 2 \
        and "\r\n" in text else "\n"
    lines = text.splitlines()
    entries = extract_headings(text, max_depth=max_depth)
    toc_lines = render_toc(entries).splitlines()
    block = [TOC_START, *toc_lines, TOC_END]
    start, end = _marker_positions(lines)
    if start is not None:
        new_lines = lines[:start] + block + lines[end + 1:]
    else:
        insert_at = _body_start(lines)
        for level, _heading, line in _scan_headings(lines):
            if level == 1:
                insert_at = line  # 1-based line -> index after it
                break
        before = lines[:insert_at]
        after = lines[insert_at:]
        if before and before[-1].strip():
            before = before + [""]
        if after and after[0].strip():
            after = [""] + after
        new_lines = before + block + after
    result = newline.join(new_lines)
    if text.endswith(("\n", "\r")) or new_lines == lines:
        result += newline
    return result


@dataclass
class SkillToc:
    """One skill's table-of-contents outcome."""

    name: str
    path: Path
    # "ok" (printed) | "written" | "unchanged" | "error"
    status: str = "ok"
    entries: list[TocEntry] = field(default_factory=list)
    markdown: str = ""
    error: str | None = None
    symlinked: bool = False

    @property
    def changed(self) -> bool:
        return self.status == "written"

    @property
    def skill_file(self) -> Path:
        return self.path / SKILL_FILENAME

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "path": str(self.path),
            "skill_file": str(self.skill_file),
            "status": self.status,
            "changed": self.changed,
            "entries": [entry.to_dict() for entry in self.entries],
            "markdown": self.markdown,
            "error": self.error,
        }


@dataclass
class TocReport:
    """Table-of-contents outcome for one skill or a whole library."""

    path: Path
    kind: str  # "skill" | "library"
    skills: list[SkillToc] = field(default_factory=list)
    write: bool = False
    max_depth: int = DEFAULT_TOC_MAX_DEPTH

    @property
    def summary(self) -> dict:
        return {
            "skills": len(self.skills),
            "entries": sum(len(s.entries) for s in self.skills),
            "written": sum(1 for s in self.skills
                           if s.status == "written"),
            "unchanged": sum(1 for s in self.skills
                             if s.status == "unchanged"),
            "errors": sum(1 for s in self.skills
                          if s.status == "error"),
        }

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "kind": self.kind,
            "write": self.write,
            "max_depth": self.max_depth,
            "summary": self.summary,
            "skills": [s.to_dict() for s in self.skills],
        }


def _atomic_write(path: Path, text: str) -> None:
    """Write *text* to *path* atomically, keeping its permissions."""
    mode = stat.S_IMODE(path.stat().st_mode)
    handle, tmp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8",
                       newline="") as tmp:
            tmp.write(text)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _toc_one(folder: Path, *, write: bool, max_depth: int,
             symlinked: bool = False) -> SkillToc:
    skill_file = folder / SKILL_FILENAME
    try:
        original = skill_file.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return SkillToc(name=folder.name, path=folder, status="error",
                        symlinked=symlinked,
                        error=f"could not read {SKILL_FILENAME}: {exc}")
    name = folder.name
    try:
        fields, _body = parse_frontmatter(original)
        name = text_field(fields, "name").strip() or folder.name
    except FrontmatterError:  # broken frontmatter: headings still count
        pass
    entries = extract_headings(original, max_depth=max_depth)
    result = SkillToc(name=name, path=folder, entries=entries,
                      markdown=render_toc(entries),
                      symlinked=symlinked)
    if not write:
        return result
    try:
        updated = insert_toc(original, max_depth=max_depth)
    except SkillpackError as exc:
        result.status = "error"
        result.error = str(exc)
        return result
    if updated == original:
        result.status = "unchanged"
        return result
    if symlinked:
        result.status = "error"
        result.error = ("skill folder is a symlink — refusing to "
                        "write through a link")
        return result
    if skill_file.is_symlink():
        result.status = "error"
        result.error = (f"{SKILL_FILENAME} is a symlink — refusing "
                        "to write through a link")
        return result
    try:
        _atomic_write(skill_file, updated)
    except OSError as exc:
        result.status = "error"
        result.error = f"could not write: {exc}"
    else:
        result.status = "written"
    return result


def generate_toc(path: str | Path, *, write: bool = False,
                 max_depth: int = DEFAULT_TOC_MAX_DEPTH) -> TocReport:
    """Table of contents for the skill or library at *path*.

    With *write* false (the default) nothing is written and each
    skill reports ``ok`` with its rendered TOC; with it true the
    marker block in each ``SKILL.md`` is inserted or refreshed
    (``written``, or ``unchanged`` when already current).
    Per-skill problems (unreadable file, malformed markers,
    symlink refusals) are reported on that skill and never stop
    the rest. A missing path, a path that is not a directory, a
    library with no skill folders, or a ``max_depth`` outside
    1–6 raises :class:`SkillpackError`.
    """
    _check_max_depth(max_depth)
    root = Path(path).expanduser()
    if not root.is_dir():
        raise SkillpackError(f"not a directory: {root}")
    if (root / SKILL_FILENAME).is_file():
        return TocReport(
            path=root, kind="skill", write=write, max_depth=max_depth,
            skills=[_toc_one(root, write=write, max_depth=max_depth,
                             symlinked=root.is_symlink())])
    folders = [
        child for child in sorted(root.iterdir(), key=lambda p: p.name)
        if not child.name.startswith(".")
        and child.is_dir()
        and (child / SKILL_FILENAME).is_file()
    ]
    if not folders:
        raise SkillpackError(
            f"no {SKILL_FILENAME} in {root} and no skill folders "
            "inside it — pass a skill folder or a library directory")
    skills = [_toc_one(child, write=write, max_depth=max_depth,
                       symlinked=child.is_symlink())
              for child in folders]
    skills.sort(key=lambda s: (s.name.casefold(), s.name, s.path.name))
    return TocReport(path=root, kind="library", write=write,
                     max_depth=max_depth, skills=skills)
