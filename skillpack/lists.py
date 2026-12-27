"""Inventory Markdown lists and check list health.

``outline`` measures sections and ``headings`` checks the heading
hierarchy, but nothing looks at the lists inside a skill — the
steps, checklists, and option bullets most instructions are made
of. ``lists`` is that close look, over every Markdown file under a
skill folder or a library directory (or one single Markdown
file)::

    skills/alpha (skill): 2 file(s), 9 item(s), 6 bullet, 3 ordered, 2 task, 1 empty, 3 issue(s), 0 error(s)
    SKILL.md — 5 item(s), 3 issue(s)
      - 'First step' (line 7)
      * 'Second step' (line 8) [mixed marker]
      1. 'Do this' (line 10)
      3. 'Then this' (line 11) [numbering break]
      - [y] 'Maybe' (line 13) [bad checkbox]
      issue line 8: bullet marker '*' differs from '-' used earlier at this indent in this file; keep one marker per level
      issue line 11: ordered item is numbered 3, expected 2; renumber the list or split it
      issue line 13: '[y]' is not a checkbox; use '[ ]' (to do) or '[x]' (done)

Items are bullet (``-``, ``*``, ``+``) and ordered (``1.``,
``1)`` — up to nine digits) markers followed by a space, a tab,
or end of line, at any indent that belongs to a list. A list
continues across blank lines (loose lists), indented
continuation lines, lazy continuation lines, and nested items;
it ends at a heading, a thematic break, two blank lines, or an
unindented paragraph after a blank line. Ordered numbering is
checked within each list against its own start number, so
``3.``/``4.``/``5.`` is sound and only a break in the sequence —
a repeat, a skip, a restart mid-list — is flagged; after a
break the written number is taken as the new expectation, so one
slip is one issue, not a cascade. Changing the ordered delimiter
(``1.`` to ``1)``) or switching between bullet and ordered at
the same indent starts a new list, as renderers treat it.

Defects are reported as issues with line numbers: an item with
no text (``empty_item``, including a bare checkbox with nothing
after it), an ordered numbering break (``numbering_break``),
bullet markers mixed at the same indent in one file
(``mixed_marker`` — the first marker used at an indent is the
file's marker for that level, and a different one later, in the
same list or a later list at that indent, is flagged; different
indents may use different markers, so ``-`` outside and ``*``
nested is fine), and task-list checkbox syntax defects
(``bad_checkbox``). A checkbox is ``[ ]`` or ``[]`` (to do) or
``[x]``/``[X]`` (done), followed by a space or end of line;
``[y]``, ``[xx]``, ``[  ]``, and a checkbox run into its text
(``[x]done``) are defects. A bracketed word that is plainly a
link — ``[guide](guide.md)``, ``[ab]`` shortcut references, or
any longer bracketed text — is item text, not a checkbox.
Frontmatter, fenced code blocks, indented code blocks (four or
more spaces with no parent list to nest under), blockquote
lines, thematic breaks (``- - -``), and HTML comments are
skipped — a list shown as an example is not a list. ``--strict``
turns any issue into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with
``headings``/``footnotes``; every Markdown file under it is
scanned), or a single ``.md``/``.markdown`` file. Lists are
checked per file: numbering and markers never carry across
files. Symlinks are never followed — a symlinked ``PATH``,
file, or folder is refused or skipped — and caches
(``__pycache__``, ``.git``, ``.pytest_cache``) are excluded. A
file that cannot be read as UTF-8 is reported as an error on
that file and never stops the rest; a missing path, a
non-Markdown file, or a library with no skill folders is an
error for the whole command. Nothing is written unless an
output file is given, and that write is atomic (temporary file
in the same folder, then rename, keeping an existing file's
permissions), refuses a symlinked destination, and refuses to
overwrite any scanned source file — a report must never destroy
the document it checks.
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
from .images import _mask_comments, _visible_lines
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .toc import _plain_text
from .validate import SKILL_FILENAME

# A list item: indent, then a bullet or ordered marker, then a
# space/tab or end of line, then the item text.
_ITEM_RE = re.compile(
    r"^(?P<indent>[ ]*)(?:(?P<bullet>[-*+])"
    r"|(?P<number>\d{1,9})(?P<delimiter>[.)]))"
    r"(?:[ \t]+(?P<text>.*)|[ \t]*)$")
# Thematic break: three or more of the same -, *, _ with spaces.
_THEMATIC_RE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
# Checkbox candidates at the start of item text: a short bracket.
# Valid forms are handled in _checkbox; a following "(" or "["
# makes it a link, not a checkbox.
_CHECKBOX_RE = re.compile(r"^\[(?P<inner>[^\]]{0,2})\](?P<rest>.*)$")


@dataclass
class ListIssue:
    """One defect in a list: what, and where."""

    line: int  # 1-based
    kind: str  # empty_item | numbering_break | mixed_marker
    #            | bad_checkbox
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class ListItem:
    """One Markdown list item in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based
    indent: int  # spaces before the marker (tabs expanded)
    depth: int  # nesting depth within its list, 1 = outermost
    kind: str  # "bullet" | "ordered"
    marker: str  # "-", "*", "+", or e.g. "3." / "3)"
    number: int | None  # ordered number; None for bullets
    text: str  # plain text, checkbox stripped; "" if empty
    task: str | None = None  # "unchecked" | "checked" | "invalid"

    @property
    def empty(self) -> bool:
        return not self.text

    @property
    def words(self) -> int:
        return len(self.text.split())

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "indent": self.indent,
            "depth": self.depth,
            "kind": self.kind,
            "marker": self.marker,
            "number": self.number,
            "text": self.text,
            "words": self.words,
            "empty": self.empty,
            "task": self.task,
        }


@dataclass
class ListsFile:
    """One Markdown file's list items and list issues."""

    path: str  # root-relative POSIX path; the file name for one file
    items: list[ListItem] = field(default_factory=list)
    issues: list[ListIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "items": [item.to_dict() for item in self.items],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class ListsReport:
    """Lists of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[ListsFile] = field(default_factory=list)

    @property
    def items(self) -> list[ListItem]:
        return [item for file in self.files for item in file.items]

    @property
    def issues(self) -> list[ListIssue]:
        return [issue for file in self.files for issue in file.issues]

    @property
    def any_issues(self) -> bool:
        return any(file.issues for file in self.files)

    @property
    def summary(self) -> dict:
        items = self.items
        return {
            "files": len(self.files),
            "items": len(items),
            "bullet_items": sum(1 for item in items
                                if item.kind == "bullet"),
            "ordered_items": sum(1 for item in items
                                 if item.kind == "ordered"),
            "task_items": sum(1 for item in items
                              if item.task in ("unchecked",
                                               "checked")),
            "empty_items": sum(1 for issue in self.issues
                               if issue.kind == "empty_item"),
            "numbering_breaks": sum(
                1 for issue in self.issues
                if issue.kind == "numbering_break"),
            "mixed_markers": sum(
                1 for issue in self.issues
                if issue.kind == "mixed_marker"),
            "bad_checkboxes": sum(
                1 for issue in self.issues
                if issue.kind == "bad_checkbox"),
            "files_without_lists": sum(
                1 for file in self.files
                if not file.items and not file.error),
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


def _checkbox(text: str) -> tuple[str | None, str, str | None]:
    """Classify a leading bracket in item *text*.

    Returns ``(task, remaining_text, defect)``: *task* is
    ``"unchecked"``/``"checked"`` for a valid checkbox,
    ``"invalid"`` for a checkbox defect (with *defect* naming
    it), and ``None`` when the bracket is ordinary text such as
    a link. *remaining_text* is the item text past the checkbox.
    """
    match = _CHECKBOX_RE.match(text)
    if not match:
        return None, text, None
    inner, rest = match.group("inner"), match.group("rest")
    if rest.startswith(("(", "[", ":")):
        return None, text, None  # a link, not a checkbox
    if inner in ("", " "):
        task = "unchecked"
    elif inner in ("x", "X"):
        task = "checked"
    elif inner.isdigit():
        return None, text, None  # e.g. [1] citation, not a checkbox
    elif len(inner) == 1 or inner.strip("xX ") == "" \
            or set(inner) == {" "}:
        # [y], [xx], [  ], [-] and kin: meant as a checkbox.
        return "invalid", rest.strip(), f"[{inner}]"
    else:
        return None, text, None  # e.g. [ab] shortcut reference
    if rest and not rest[0].isspace():
        return "invalid", rest, f"[{inner}]"
    return task, rest.strip(), None


@dataclass
class _ListContext:
    """One open list at one indent while scanning a file."""

    indent: int
    kind: str  # "bullet" | "ordered"
    marker: str  # bullet marker, or ordered delimiter
    expected: int = 0  # next ordered number expected


def check_lists(text: str, *, source: str = "") -> ListsFile:
    """The list items in one Markdown document, lists checked.

    Each item is tagged with *source*. Empty items, ordered
    numbering breaks (measured from each list's own start
    number), bullet markers mixed at the same indent in the
    file, and checkbox syntax defects are issues. Frontmatter,
    fenced and indented code, blockquotes, thematic breaks, and
    HTML comments are skipped.
    """
    lines = text.splitlines()
    visible = _mask_comments(_visible_lines(lines))
    file = ListsFile(path=source)
    contexts: list[_ListContext] = []  # open lists, shallow first
    markers_by_indent: dict[int, str] = {}
    blank_streak = 0
    previous_blank = True
    previous_paragraph = False

    for index, raw_line in enumerate(visible):
        lineno = index + 1
        if raw_line is None:  # frontmatter or fenced code
            previous_blank = True
            previous_paragraph = False
            continue
        line = raw_line.expandtabs(4)
        if not line.strip():
            blank_streak += 1
            if blank_streak >= 2:
                contexts.clear()
            previous_blank = True
            previous_paragraph = False
            continue
        was_blank = previous_blank
        was_paragraph = previous_paragraph
        previous_paragraph = False
        previous_blank = False
        blank_streak = 0
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        if stripped.startswith(">"):
            continue  # quoted list: not this document's list
        if _THEMATIC_RE.match(line) or _HEADING_RE.match(line):
            contexts.clear()
            continue
        match = _ITEM_RE.match(line)
        if match is None:
            # Paragraph or continuation text. An unindented
            # paragraph after a blank line ends any open list; a
            # lazy or indented continuation keeps it open.
            if indent == 0 and was_blank:
                contexts.clear()
            previous_paragraph = True
            continue
        if indent >= 4 and not any(
                context.indent < indent for context in contexts):
            continue  # indented code block, not a nested item
        if was_paragraph and not contexts and (
                (match.group("number") is not None
                 and int(match.group("number")) != 1)
                or not (match.group("text") or "").strip()):
            # An ordered list interrupting a paragraph must start
            # at 1, and an empty item cannot interrupt one at all;
            # either way this line is paragraph text.
            previous_paragraph = True
            continue
        bullet = match.group("bullet")
        kind = "bullet" if bullet else "ordered"
        number = (None if bullet
                  else int(match.group("number")))
        marker = bullet or f"{number}{match.group('delimiter')}"
        # Deeper lists end when an item returns to a shallower
        # indent; a kind or delimiter change at this indent
        # starts a new list here.
        contexts = [context for context in contexts
                    if context.indent <= indent]
        context = contexts[-1] if contexts \
            and contexts[-1].indent == indent else None
        if context is not None and (
                context.kind != kind
                or (kind == "ordered"
                    and context.marker
                    != match.group("delimiter"))):
            contexts.pop()
            context = None
        if context is None:
            context = _ListContext(
                indent=indent, kind=kind,
                marker=bullet or match.group("delimiter"),
                expected=(number + 1) if number is not None else 0)
            contexts.append(context)
        elif kind == "ordered":
            if number != context.expected:
                file.issues.append(ListIssue(
                    line=lineno, kind="numbering_break",
                    message=f"ordered item is numbered {number}, "
                            f"expected {context.expected}; "
                            "renumber the list or split it"))
            context.expected = number + 1
        if kind == "bullet":
            first_marker = markers_by_indent.setdefault(
                indent, bullet)
            if bullet != first_marker:
                file.issues.append(ListIssue(
                    line=lineno, kind="mixed_marker",
                    message=f"bullet marker '{bullet}' differs "
                            f"from '{first_marker}' used earlier "
                            "at this indent in this file; keep "
                            "one marker per level"))
        raw_text = (match.group("text") or "").strip()
        task, rest, defect = _checkbox(raw_text)
        if defect is not None:
            file.issues.append(ListIssue(
                line=lineno, kind="bad_checkbox",
                message=f"'{defect}' is not a checkbox; use "
                        "'[ ]' (to do) or '[x]' (done)"))
            item_text = rest
        elif task is not None:
            item_text = rest
        else:
            item_text = raw_text
        if not item_text:
            file.issues.append(ListIssue(
                line=lineno, kind="empty_item",
                message="list item has no text; give it content "
                        "or remove it"))
        file.items.append(ListItem(
            source=source, line=lineno, indent=indent,
            depth=len(contexts), kind=kind, marker=marker,
            number=number, text=_plain_text(item_text),
            task=task))

    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _lists_file(path: Path, label: str) -> ListsFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return ListsFile(path=label,
                         error=f"could not read: {exc}")
    file = check_lists(text, source=label)
    file.path = label
    return file


def build_lists(path: str | Path) -> ListsReport:
    """Check lists in the file, skill, or library at *path*.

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
        return ListsReport(
            path=str(path), kind="file",
            files=[_lists_file(root, root.name)])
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
    return ListsReport(
        path=str(path), kind=kind,
        files=[_lists_file(candidate,
                           candidate.relative_to(root).as_posix())
               for candidate in candidates])


def render_lists(report: ListsReport) -> str:
    """The report as text: one section per file, items indented
    by depth so the nesting (and its breaks) is visible."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['items']} item(s), "
             f"{summary['bullet_items']} bullet, "
             f"{summary['ordered_items']} ordered, "
             f"{summary['task_items']} task, "
             f"{summary['empty_items']} empty, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    flags = {"empty_item": "[empty]",
             "numbering_break": "[numbering break]",
             "mixed_marker": "[mixed marker]",
             "bad_checkbox": "[bad checkbox]"}
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.items)} "
                     f"item(s), {len(file.issues)} issue(s)")
        if not file.items:
            lines.append("  (no lists)")
        issue_kinds: dict[int, list[str]] = {}
        for issue in file.issues:
            issue_kinds.setdefault(issue.line, []).append(issue.kind)
        for item in file.items:
            indent = "  " + "  " * (item.depth - 1)
            preview = item.text
            if len(preview) > 80:
                preview = preview[:77].rstrip() + "..."
            box = {"unchecked": "[ ] ", "checked": "[x] ",
                   "invalid": "[?] "}.get(item.task or "", "")
            line = (f"{indent}{item.marker} {box}{preview!r} "
                    f"(line {item.line})")
            for kind in issue_kinds.get(item.line, []):
                line += f" {flags[kind]}"
            lines.append(line)
        for issue in file.issues:
            lines.append(f"  issue line {issue.line}: "
                         f"{issue.message}")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: ListsReport, destination: Path) -> bool:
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


def write_lists(report: ListsReport, output: str | Path, *,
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
            else render_lists(report))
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
