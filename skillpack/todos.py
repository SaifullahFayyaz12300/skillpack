"""Inventory TODO/FIXME/XXX/HACK/NOTE markers in Markdown files.

``lint`` already warns that placeholder text (TODO/TBD/FIXME/XXX/
lorem ipsum) was left behind, one warning per line, as part of its
wider content-quality pass. ``todos`` is the dedicated inventory
behind that warning: every work marker in every Markdown file
under a skill folder or a library directory (or one single
Markdown file), with its file, line, column, kind, optional owner,
the text that follows it, and where it was found::

    skills/alpha (skill): 2 file(s), 3 marker(s), 2 actionable, 0 error(s)
    SKILL.md — 2 marker(s)
      SKILL.md:9: TODO (prose): write the worked example
      SKILL.md:14: FIXME(alice) (comment): the link below is stale
    notes.md — 1 marker(s)
      notes.md:3: NOTE (prose): kept for the next editor

Five kinds are recognised, uppercase only — ``TODO``, ``FIXME``,
``XXX``, ``HACK``, and ``NOTE`` — so ordinary prose words ("note
that …", "a hack") and identifiers (``TODOS``, ``HACKED``,
``my_TODO``) are not markers, and an escaped ``\\TODO`` is literal
text. An owner in immediate parentheses (``TODO(alice): …``) is
captured separately; the marker text is the rest of the line up to
the next marker on that line, stripped of its leading ``:``/``-``
separator and of a trailing HTML-comment close. Several markers on
one line are each inventoried. ``TODO`` and ``FIXME`` are the
*actionable* kinds: ``--strict`` exits 1 when any of them is found,
for CI, while ``XXX``/``HACK``/``NOTE`` are reported but never fail
the check on their own.

Where a marker sits is recorded as its context, and — unlike
``images``/``tables``, which skip examples — nothing that can hold
real unfinished work is skipped: markers in YAML frontmatter (the
scaffold ``description: TODO: …``), in fenced code blocks (an
unfinished example is unfinished work), and inside HTML comments
(``<!-- TODO: … -->``, the classic hidden reminder) are all
inventoried and tagged ``frontmatter``/``code``/``comment``; the
rest are ``prose``. The one exclusion is an inline code span in
prose: writing `` `TODO` `` *about* the marker is a mention, not a
work item, so matched backtick spans are blanked before scanning
(their columns are preserved). Fence delimiter lines themselves
are not scanned.

``PATH`` is one skill folder (it contains ``SKILL.md``), a library
directory whose immediate, non-hidden subfolders containing
``SKILL.md`` are its skills (as with ``images``/``tables``; every
Markdown file under it is scanned), or a single
``.md``/``.markdown`` file. Symlinks are never followed — a
symlinked ``PATH``, file, or folder is refused or skipped — and
caches (``__pycache__``, ``.git``, ``.pytest_cache``) are excluded.
A file that cannot be read as UTF-8 is reported as an error on that
file and never stops the rest; a missing path, a non-Markdown file,
or a library with no skill folders is an error for the whole
command. Nothing is written unless an output file is given, and
that write is atomic (temporary file in the same folder, then
rename, keeping an existing file's permissions), refuses a
symlinked destination, and refuses to overwrite any scanned source
file — a report must never destroy the document it inventories.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .images import _mask_code_spans
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .toc import _FENCE_RE, _body_start
from .validate import SKILL_FILENAME

MARKER_KINDS = ("TODO", "FIXME", "XXX", "HACK", "NOTE")
ACTIONABLE_KINDS = ("TODO", "FIXME")
_MARKER_RE = re.compile(
    r"(?<![A-Za-z0-9_\\])(TODO|FIXME|XXX|HACK|NOTE)"
    r"(?![A-Za-z0-9_])")
_OWNER_RE = re.compile(r"\(([^()\n]{1,80})\)")
_SEPARATOR_RE = re.compile(r"^[\s:\-–—]+")


@dataclass
class TodoMarker:
    """One work marker and where it was found."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based
    column: int  # 1-based, in characters
    kind: str  # TODO | FIXME | XXX | HACK | NOTE
    text: str = ""  # rest of the line, separator stripped
    owner: str | None = None  # TODO(alice) -> "alice"
    context: str = "prose"  # prose | code | comment | frontmatter

    @property
    def actionable(self) -> bool:
        return self.kind in ACTIONABLE_KINDS

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "column": self.column,
            "kind": self.kind,
            "text": self.text,
            "owner": self.owner,
            "context": self.context,
            "actionable": self.actionable,
        }


@dataclass
class TodosFile:
    """One Markdown file's markers (or why it could not be read)."""

    path: str  # root-relative POSIX path; the file name for one file
    markers: list[TodoMarker] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "markers": [marker.to_dict() for marker in self.markers],
            "error": self.error,
        }


@dataclass
class TodosReport:
    """Markers of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[TodosFile] = field(default_factory=list)

    @property
    def markers(self) -> list[TodoMarker]:
        return [marker for file in self.files
                for marker in file.markers]

    @property
    def any_actionable(self) -> bool:
        return any(marker.actionable for marker in self.markers)

    @property
    def summary(self) -> dict:
        markers = self.markers
        summary = {
            "files": len(self.files),
            "markers": len(markers),
            "actionable": sum(1 for m in markers if m.actionable),
            "files_with_markers": sum(
                1 for file in self.files if file.markers),
            "errors": sum(1 for file in self.files if file.error),
        }
        for kind in MARKER_KINDS:
            summary[kind.lower()] = sum(
                1 for m in markers if m.kind == kind)
        for context in ("prose", "code", "comment", "frontmatter"):
            summary[context] = sum(
                1 for m in markers if m.context == context)
        return summary

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "summary": self.summary,
            "files": [file.to_dict() for file in self.files],
        }


def _comment_spans(line: str, in_comment: bool
                   ) -> tuple[list[tuple[int, int]], bool]:
    """HTML-comment spans in *line* and the state at its end.

    Spans are ``(start, end)`` character ranges covering the
    ``<!--``/``-->`` delimiters too; a comment may span lines, in
    which case *in_comment* carries over.
    """
    spans: list[tuple[int, int]] = []
    index = 0
    start = 0 if in_comment else None
    while index < len(line):
        if in_comment:
            end = line.find("-->", index)
            if end == -1:
                break
            spans.append((start or 0, end + 3))
            in_comment = False
            start = None
            index = end + 3
        elif line.startswith("<!--", index):
            in_comment = True
            start = index
            index += 4
        else:
            index += 1
    if in_comment:
        spans.append((start or 0, len(line)))
    return spans, in_comment


def _scan_line(line: str, *, source: str, lineno: int,
               context: str,
               comment_spans: list[tuple[int, int]] = (),
               text_line: str | None = None
               ) -> list[TodoMarker]:
    """Every marker in one already-prepared line.

    *line* is what is searched (code spans already blanked in
    prose); *text_line*, when given, is the original line the
    marker text and owner are read from, so a code span inside the
    text survives in the report.
    """
    shown = line if text_line is None else text_line
    matches = list(_MARKER_RE.finditer(line))
    markers = []
    for position, match in enumerate(matches):
        rest_start = match.end()
        owner = None
        owner_match = _OWNER_RE.match(shown, rest_start)
        if owner_match and owner_match.group(1).strip():
            owner = owner_match.group(1).strip()
            rest_start = owner_match.end()
        rest_end = (matches[position + 1].start()
                    if position + 1 < len(matches) else len(line))
        text = _SEPARATOR_RE.sub("", shown[rest_start:rest_end])
        text = text.rstrip()
        if text.endswith("-->"):
            text = text[:-3].rstrip()
        marker_context = context
        if context == "prose" and any(
                start <= match.start() < end
                for start, end in comment_spans):
            marker_context = "comment"
        markers.append(TodoMarker(
            source=source, line=lineno, column=match.start() + 1,
            kind=match.group(1), text=text, owner=owner,
            context=marker_context))
    return markers


def extract_todos(text: str, *, source: str = "") -> list[TodoMarker]:
    """The work markers in one Markdown document's *text*, in order.

    Each marker is tagged with *source*. Frontmatter, fenced code,
    and HTML comments are scanned and tagged by context; inline
    code spans in prose are mentions, not markers, and are skipped
    (see the module docstring).
    """
    lines = text.splitlines()
    body_start = _body_start(lines)
    markers: list[TodoMarker] = []
    fence_char = ""
    fence_len = 0
    in_comment = False
    for index, line in enumerate(lines):
        lineno = index + 1
        if index < body_start:
            # Inside closed frontmatter (the --- lines hold no
            # markers, but scanning them is harmless and keeps the
            # rule simple: everything before the body is frontmatter).
            markers.extend(_scan_line(
                line, source=source, lineno=lineno,
                context="frontmatter"))
            continue
        fence = _FENCE_RE.match(line)
        if fence_char:
            if fence and fence.group(1)[0] == fence_char \
                    and len(fence.group(1)) >= fence_len \
                    and not fence.group(2).strip():
                fence_char = ""
            else:
                markers.extend(_scan_line(
                    line, source=source, lineno=lineno,
                    context="code"))
            continue
        if fence and not (fence.group(1)[0] == "`"
                          and "`" in fence.group(2)):
            fence_char = fence.group(1)[0]
            fence_len = len(fence.group(1))
            continue
        masked = _mask_code_spans(line)
        spans, in_comment = _comment_spans(masked, in_comment)
        markers.extend(_scan_line(
            masked, source=source, lineno=lineno, context="prose",
            comment_spans=spans, text_line=line))
    return markers


def _todos_file(path: Path, label: str) -> TodosFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return TodosFile(path=label, error=f"could not read: {exc}")
    return TodosFile(path=label,
                     markers=extract_todos(text, source=label))


def build_todos(path: str | Path) -> TodosReport:
    """Inventory markers in the file, skill, or library at *path*.

    Per-file read problems are reported on that file and never stop
    the rest. A missing path, a symlinked path, a file that is not
    Markdown, a directory that is neither a skill nor a library with
    skill folders, or a folder with no readable Markdown files
    (only symlinked ones, say) raises :class:`SkillpackError`.
    Nothing is written.
    """
    root = Path(path).expanduser()
    if root.is_symlink():
        raise SkillpackError(
            f"refusing to follow a symlink: {path}")
    if root.is_file():
        if root.suffix.lower() not in _MARKDOWN_SUFFIXES:
            raise SkillpackError(
                f"not a Markdown file: {path} — pass a .md file, a "
                "skill folder, or a library directory")
        return TodosReport(
            path=str(path), kind="file",
            files=[_todos_file(root, root.name)])
    if not root.is_dir():
        raise SkillpackError(f"no such file or directory: {path}")
    if (root / SKILL_FILENAME).is_file():
        kind = "skill"
    elif any(not child.name.startswith(".") and not child.is_symlink()
             and child.is_dir()
             and (child / SKILL_FILENAME).is_file()
             for child in root.iterdir()):
        kind = "library"
    else:
        raise SkillpackError(
            f"no {SKILL_FILENAME} in {path} and no skill folders "
            "inside it — pass a Markdown file, a skill folder, or a "
            "library directory")
    files = [_todos_file(candidate,
                         candidate.relative_to(root).as_posix())
             for candidate in _markdown_files(root)]
    if not files:
        raise SkillpackError(
            f"no Markdown files to scan in {path} "
            "(symlinks are not followed, caches are excluded)")
    return TodosReport(path=str(path), kind=kind, files=files)


def render_todos(report: TodosReport) -> str:
    """The report as text: one section per file, file:line markers."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['markers']} marker(s), "
             f"{summary['actionable']} actionable, "
             f"{summary['errors']} error(s)"]
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.markers)} marker(s)")
        if not file.markers:
            lines.append("  (no markers)")
        for marker in file.markers:
            shown = marker.kind
            if marker.owner:
                shown += f"({marker.owner})"
            line = (f"  {file.path}:{marker.line}: {shown} "
                    f"({marker.context})")
            if marker.text:
                line += f": {marker.text}"
            lines.append(line)
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: TodosReport, destination: Path) -> bool:
    """True when *destination* is a file the report was built from."""
    root = Path(report.path).expanduser()
    try:
        resolved = destination.resolve()
    except OSError:
        return False
    candidates = [root]
    if report.kind == "file":
        candidates.extend(
            root.parent / file.path for file in report.files)
    else:
        candidates.extend(root / file.path for file in report.files)
    for candidate in candidates:
        try:
            if resolved == candidate.resolve():
                return True
        except OSError:
            continue
        # Same inode under a different name (hard link) is still
        # the source file.
        try:
            if destination.exists() and candidate.exists() \
                    and os.path.samefile(destination, candidate):
                return True
        except OSError:
            continue
    return False


def write_todos(report: TodosReport, output: str | Path, *,
                as_json: bool = False) -> Path:
    """Write *report* to *output* atomically; return the file.

    Text by default, the ``--json`` shape with *as_json*. Parent
    folders are created and an existing file is overwritten,
    keeping its permissions; a symlinked destination is refused —
    symlinks are never followed — and so is any destination that
    is one of the scanned source files. The write goes to a
    temporary file in the same folder and is renamed over the
    destination, so a failure never leaves a half-written report.
    Raises :class:`SkillpackError` on refusal or write failure.
    """
    destination = Path(output).expanduser()
    if destination.is_symlink():
        raise SkillpackError(
            f"refusing to write through a symlink: {output}")
    if _is_source(report, destination):
        raise SkillpackError(
            f"refusing to overwrite a scanned source file: {output}")
    text = (json.dumps(report.to_dict(), indent=2) + "\n" if as_json
            else render_todos(report))
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        mode = (stat.S_IMODE(destination.stat().st_mode)
                if destination.exists() else None)
        handle, tmp_name = tempfile.mkstemp(
            dir=destination.parent,
            prefix=f".{destination.name}.", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8",
                           newline="") as tmp:
                tmp.write(text)
            if mode is not None:
                os.chmod(tmp_name, mode)
            os.replace(tmp_name, destination)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise SkillpackError(
            f"could not write {output}: {exc}") from exc
    return destination
