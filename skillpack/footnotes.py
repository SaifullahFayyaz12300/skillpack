"""Inventory Markdown footnotes and check references vs definitions.

``links`` and ``anchors`` deliberately ignore footnote references —
they are not links — so nothing checked that every ``[^label]``
actually has a ``[^label]: …`` definition, or that every definition
is used. ``footnotes`` is that close look, over every Markdown file
under a skill folder or a library directory (or one single Markdown
file)::

    skills/alpha (skill): 2 file(s), 4 reference(s), 3 definition(s), 1 undefined, 1 unused, 2 issue(s), 0 error(s)
    SKILL.md — 3 reference(s), 2 definition(s), 1 issue(s)
      [^1] — definition line 9, 2 reference(s), rendered as 1: 'The source.'
      [^note] — definition line 11, 0 reference(s) [unused]: 'Never cited.'
      SKILL.md:5: [^1] — ok
      SKILL.md:7: [^gone] — undefined (did you mean [^note]?)

A reference is ``[^label]`` in the text; a definition is
``[^label]: text`` at up to three spaces of indent, with
continuation lines indented four spaces (or a tab), blank lines
between paragraphs included. References inside a definition's own
text count too — a note may cite another note — but the defining
label itself is not a reference. Labels match case-insensitively,
as renderers fold them, and each referenced definition is numbered
by the order its label is first referenced, which is the number a
renderer shows regardless of the label written. A label must be
non-empty and contain no whitespace; anything else is not a
footnote a renderer will recognise.

Defects are reported as issues with line numbers: a reference with
no definition (``undefined_reference``, with a did-you-mean
suggestion when a close label is defined), a definition nothing
references (``unused_definition``), a label defined twice
(``duplicate_definition``; the first definition wins, as in
CommonMark), a definition with no text at all, on its own line or
in continuations (``empty_definition``), and an empty or
whitespace-bearing label (``empty_label`` / ``invalid_label``).
Frontmatter, fenced code blocks, inline code spans, and HTML
comments are skipped — a footnote shown as an example is not a
footnote — and an escaped ``\\[`` is literal text. ``--strict``
turns any issue into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a library
directory whose immediate, non-hidden subfolders containing
``SKILL.md`` are its skills (as with ``anchors``/``images``; every
Markdown file under it is scanned), or a single ``.md``/``.markdown``
file. Footnotes never cross files: each file's references are
checked against that file's own definitions. Symlinks are never
followed — a symlinked ``PATH``, file, or folder is refused or
skipped — and caches (``__pycache__``, ``.git``, ``.pytest_cache``)
are excluded. A file that cannot be read as UTF-8 is reported as an
error on that file and never stops the rest; a missing path, a
non-Markdown file, or a library with no skill folders is an error
for the whole command. Nothing is written unless an output file is
given, and that write is atomic (temporary file in the same folder,
then rename, keeping an existing file's permissions), refuses a
symlinked destination, and refuses to overwrite any scanned source
file — a report must never destroy the document it checks.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .images import _mask_code_spans, _mask_comments, _visible_lines
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .validate import SKILL_FILENAME

_DEF_RE = re.compile(r"^ {0,3}\[\^([^\]]*)\]:[ \t]*(.*)$")
_CONTINUATION_RE = re.compile(r"^(?: {4}|\t)(.*)$")


@dataclass
class FootnoteIssue:
    """One defect in a footnote: what, and where."""

    line: int  # 1-based
    kind: str  # undefined_reference | unused_definition |
    #            duplicate_definition | empty_definition |
    #            empty_label | invalid_label
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class FootnoteDefinition:
    """One ``[^label]: text`` definition in a Markdown file."""

    source: str  # root-relative POSIX path; "" for bare text
    label: str  # as written, stripped
    line: int  # 1-based, the definition line
    end_line: int  # 1-based, last line of its text
    text: str  # definition text, continuations joined
    references: int = 0  # references landing on this definition
    number: int | None = None  # rendered number, by first reference
    duplicate: bool = False  # label already defined earlier

    @property
    def words(self) -> int:
        return len(self.text.split())

    @property
    def used(self) -> bool:
        return self.references > 0

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "label": self.label,
            "line": self.line,
            "end_line": self.end_line,
            "text": self.text,
            "words": self.words,
            "references": self.references,
            "number": self.number,
            "duplicate": self.duplicate,
            "used": self.used,
        }


@dataclass
class FootnoteReference:
    """One ``[^label]`` reference and whether it resolves."""

    source: str  # root-relative POSIX path; "" for bare text
    label: str  # as written, stripped
    line: int  # 1-based
    column: int  # 1-based, in characters
    status: str = "undefined"  # ok | undefined | invalid
    number: int | None = None  # rendered number when ok
    suggestion: str | None = None  # closest defined label, if any

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "label": self.label,
            "line": self.line,
            "column": self.column,
            "status": self.status,
            "number": self.number,
            "suggestion": self.suggestion,
        }


@dataclass
class FootnotesFile:
    """One Markdown file's footnote references, definitions, issues."""

    path: str  # root-relative POSIX path; the file name for one file
    references: list[FootnoteReference] = field(default_factory=list)
    definitions: list[FootnoteDefinition] = field(
        default_factory=list)
    issues: list[FootnoteIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "references": [ref.to_dict() for ref in self.references],
            "definitions": [definition.to_dict()
                            for definition in self.definitions],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class FootnotesReport:
    """Footnotes of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[FootnotesFile] = field(default_factory=list)

    @property
    def references(self) -> list[FootnoteReference]:
        return [ref for file in self.files for ref in file.references]

    @property
    def definitions(self) -> list[FootnoteDefinition]:
        return [definition for file in self.files
                for definition in file.definitions]

    @property
    def issues(self) -> list[FootnoteIssue]:
        return [issue for file in self.files for issue in file.issues]

    @property
    def any_issues(self) -> bool:
        return any(file.issues for file in self.files)

    @property
    def summary(self) -> dict:
        references = self.references
        definitions = self.definitions
        return {
            "files": len(self.files),
            "references": len(references),
            "definitions": len(definitions),
            "unique_labels": len({
                definition.label.casefold()
                for definition in definitions
                if not definition.duplicate}),
            "ok": sum(1 for ref in references if ref.status == "ok"),
            "undefined": sum(1 for ref in references
                             if ref.status == "undefined"),
            "invalid": sum(1 for ref in references
                           if ref.status == "invalid"),
            "used_definitions": sum(
                1 for definition in definitions
                if definition.used and not definition.duplicate),
            "unused_definitions": sum(
                1 for definition in definitions
                if not definition.used and not definition.duplicate),
            "duplicate_definitions": sum(
                1 for definition in definitions
                if definition.duplicate),
            "empty_definitions": sum(
                1 for definition in definitions
                if not definition.text),
            "files_with_issues": sum(
                1 for file in self.files if file.issues),
            "issues": sum(len(file.issues) for file in self.files),
            "errors": sum(1 for file in self.files if file.error),
        }

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "summary": self.summary,
            "files": [file.to_dict() for file in self.files],
        }


def _label_problem(label: str) -> str | None:
    """The issue kind for an unusable label, else None."""
    if not label:
        return "empty_label"
    if any(char.isspace() for char in label):
        return "invalid_label"
    return None


def _definitions(visible: list[str | None], source: str
                 ) -> tuple[list[FootnoteDefinition],
                            list[FootnoteIssue], dict[int, int]]:
    """Every definition in the visible lines.

    Also returns, per definition line index, the column scanning
    for references should start at (just past the colon), so the
    defining label is never counted as a reference to itself.
    """
    definitions: list[FootnoteDefinition] = []
    issues: list[FootnoteIssue] = []
    scan_from: dict[int, int] = {}
    seen: dict[str, FootnoteDefinition] = {}

    index = 0
    while index < len(visible):
        line = visible[index]
        match = _DEF_RE.match(line) if line is not None else None
        if not match:
            index += 1
            continue
        label = match.group(1).strip()
        scan_from[index] = match.start(2)
        parts = [match.group(2).strip()] if match.group(2).strip() \
            else []
        end = index
        # Continuations: indented lines, with blank lines between
        # paragraphs. A blank run only belongs to the definition
        # when an indented line follows it.
        cursor = index + 1
        while cursor < len(visible):
            following = visible[cursor]
            if following is None:
                break
            continuation = _CONTINUATION_RE.match(following)
            if continuation:
                if continuation.group(1).strip():
                    parts.append(continuation.group(1).strip())
                end = cursor
                cursor += 1
                continue
            if not following.strip():
                lookahead = cursor + 1
                while lookahead < len(visible) \
                        and visible[lookahead] is not None \
                        and not visible[lookahead].strip():
                    lookahead += 1
                if lookahead < len(visible) \
                        and visible[lookahead] is not None \
                        and _CONTINUATION_RE.match(
                            visible[lookahead]):
                    cursor = lookahead
                    continue
            break
        definition = FootnoteDefinition(
            source=source, label=label, line=index + 1,
            end_line=end + 1, text=" ".join(parts))
        definitions.append(definition)
        problem = _label_problem(label)
        if problem == "empty_label":
            issues.append(FootnoteIssue(
                line=index + 1, kind=problem,
                message="footnote definition has an empty label; "
                        "write [^label]: with a label a reference "
                        "can name"))
        elif problem == "invalid_label":
            issues.append(FootnoteIssue(
                line=index + 1, kind=problem,
                message=f"footnote label [^{label}] contains "
                        "whitespace; renderers do not recognise "
                        "it as a footnote"))
        else:
            key = label.casefold()
            if key in seen:
                definition.duplicate = True
                issues.append(FootnoteIssue(
                    line=index + 1, kind="duplicate_definition",
                    message=f"footnote [^{label}] is defined "
                            f"again; the first definition (line "
                            f"{seen[key].line}) wins"))
            else:
                seen[key] = definition
        if not definition.text:
            issues.append(FootnoteIssue(
                line=index + 1, kind="empty_definition",
                message=f"footnote [^{label}] has no text; a "
                        "reference to it renders an empty note"))
        index = end + 1
    return definitions, issues, scan_from


def extract_footnotes(text: str, *, source: str = "") -> FootnotesFile:
    """The footnote references and definitions in one document.

    Each reference and definition is tagged with *source*.
    References resolve against the document's own definitions
    (first definition of a label wins, labels case-insensitive)
    and are numbered in first-reference order. Frontmatter,
    fenced code, inline code spans, and HTML comments are skipped.
    """
    lines = text.splitlines()
    visible = _mask_comments(_visible_lines(lines))
    definitions, issues, scan_from = _definitions(visible, source)
    file = FootnotesFile(path=source, definitions=definitions,
                         issues=issues)
    by_label = {definition.label.casefold(): definition
                for definition in definitions
                if not definition.duplicate
                and _label_problem(definition.label) is None}

    for line_index, raw in enumerate(visible):
        if raw is None:
            continue
        line = _mask_code_spans(raw)
        position = scan_from.get(line_index, 0)
        while position < len(line):
            if line[position] == "\\" and position + 1 < len(line):
                position += 2
                continue
            if not line.startswith("[^", position):
                position += 1
                continue
            close = line.find("]", position + 2)
            if close == -1:
                position += 2
                continue
            raw_label = line[position + 2:close]
            if "[" in raw_label:
                position += 2
                continue
            label = raw_label.strip()
            reference = FootnoteReference(
                source=source, label=label, line=line_index + 1,
                column=position + 1)
            file.references.append(reference)
            problem = _label_problem(label)
            if problem == "empty_label":
                reference.status = "invalid"
                file.issues.append(FootnoteIssue(
                    line=line_index + 1, kind=problem,
                    message="footnote reference [^] has an empty "
                            "label and names no definition"))
            elif problem == "invalid_label":
                reference.status = "invalid"
                file.issues.append(FootnoteIssue(
                    line=line_index + 1, kind=problem,
                    message=f"footnote label [^{label}] contains "
                            "whitespace; renderers do not "
                            "recognise it as a footnote"))
            position = close + 1

    # Resolve in document order, numbering by first reference.
    next_number = 1
    for reference in file.references:
        if reference.status == "invalid":
            continue
        definition = by_label.get(reference.label.casefold())
        if definition is None:
            reference.status = "undefined"
            close = difflib.get_close_matches(
                reference.label,
                sorted({d.label for d in by_label.values()}),
                n=1, cutoff=0.6)
            reference.suggestion = close[0] if close else None
            message = (f"footnote [^{reference.label}] has no "
                       "definition")
            if reference.suggestion:
                message += \
                    f" (did you mean [^{reference.suggestion}]?)"
            file.issues.append(FootnoteIssue(
                line=reference.line, kind="undefined_reference",
                message=message))
            continue
        reference.status = "ok"
        definition.references += 1
        if definition.number is None:
            definition.number = next_number
            next_number += 1
        reference.number = definition.number

    for definition in definitions:
        if not definition.duplicate and not definition.used \
                and _label_problem(definition.label) is None:
            file.issues.append(FootnoteIssue(
                line=definition.line, kind="unused_definition",
                message=f"footnote [^{definition.label}] is "
                        "defined but never referenced"))

    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _footnotes_file(path: Path, label: str) -> FootnotesFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return FootnotesFile(path=label,
                             error=f"could not read: {exc}")
    file = extract_footnotes(text, source=label)
    file.path = label
    return file


def build_footnotes(path: str | Path) -> FootnotesReport:
    """Check footnotes in the file, skill, or library at *path*.

    Per-file read problems are reported on that file and never
    stop the rest. A missing path, a symlinked path, a file that
    is not Markdown, a directory that is neither a skill nor a
    library with skill folders, or a folder with no readable
    Markdown files (only symlinked ones, say) raises
    :class:`SkillpackError`. Nothing is written.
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
        return FootnotesReport(
            path=str(path), kind="file",
            files=[_footnotes_file(root, root.name)])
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
    candidates = _markdown_files(root)
    if not candidates:
        raise SkillpackError(
            f"no Markdown files to scan in {path} "
            "(symlinks are not followed, caches are excluded)")
    return FootnotesReport(
        path=str(path), kind=kind,
        files=[_footnotes_file(candidate,
                               candidate.relative_to(root).as_posix())
               for candidate in candidates])


def render_footnotes(report: FootnotesReport) -> str:
    """The report as text: one section per file, notes, references."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['references']} reference(s), "
             f"{summary['definitions']} definition(s), "
             f"{summary['undefined']} undefined, "
             f"{summary['unused_definitions']} unused, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.references)} "
                     f"reference(s), {len(file.definitions)} "
                     f"definition(s), {len(file.issues)} issue(s)")
        if not file.definitions and not file.references:
            lines.append("  (no footnotes)")
        for definition in file.definitions:
            line = (f"  [^{definition.label}] — definition line "
                    f"{definition.line}, "
                    f"{definition.references} reference(s)")
            if definition.duplicate:
                line += " [duplicate]"
            elif not definition.used:
                line += " [unused]"
            if definition.number is not None:
                line += f", rendered as {definition.number}"
            preview = definition.text
            if len(preview) > 80:
                preview = preview[:77].rstrip() + "..."
            line += f": {preview!r}" if preview else ": (empty)"
            lines.append(line)
        for reference in file.references:
            line = (f"  {file.path}:{reference.line}: "
                    f"[^{reference.label}] — {reference.status}")
            if reference.suggestion:
                line += f" (did you mean [^{reference.suggestion}]?)"
            lines.append(line)
        for issue in file.issues:
            lines.append(f"  issue line {issue.line}: "
                         f"{issue.message}")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: FootnotesReport, destination: Path) -> bool:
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


def write_footnotes(report: FootnotesReport, output: str | Path, *,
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
            else render_footnotes(report))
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
