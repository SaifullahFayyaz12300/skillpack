"""Inventory Markdown emphasis and check emphasis health.

``blockquotes`` checks the quoted material and ``lists`` the
steps, but nothing looks at the emphasis inside the prose —
the bolded warnings and italicised terms a reader scans for.
One stray ``**`` quietly bolds the rest of a skill, and an
empty ``** **`` renders as literal asterisks. ``emphasis``
is that close look, over every Markdown file under a skill
folder or a library directory (or one single Markdown
file)::

    skills/alpha (skill): 2 file(s), 5 span(s), 2 bold, 2 italic, 0 bold+italic, 1 strikethrough, 1 empty, 2 issue(s), 0 error(s)
    SKILL.md — 5 span(s), 2 issue(s)
      line 9 ** 'Never skip this' [bold]
      line 11 * 'carefully' [italic]
      line 13 ~~ 'old way' [strikethrough]
      line 15 ** '' [empty]
      issue line 15: empty emphasis '** **' has nothing inside it; give it text or remove the markers
      issue line 17: unbalanced '**' never closes; add the closing '**' or escape it as '\\*\\*'

Spans are ``*italic*``, ``**bold**``, ``***bold italic***``
(and the ``_``/``__``/``___`` spellings), and
``~~strikethrough~~``, each listed with its line range,
marker, kind, and text. Nesting works as renderers treat
it: ``**bold *italic* bold**`` is two spans. Defects are
reported as issues with line numbers: a marker that never
pairs up (``unbalanced_emphasis`` — ``**bold`` with no
close, or a stray closer such as ``word**``), emphasis with
nothing inside it (``empty_emphasis`` — ``****``,
``** **``, ``* *``, ``~~ ~~``), and a span that crosses a
blank line (``emphasis_spans_blank_line`` — renderers end
the paragraph there, so the markers usually pair with
something unintended or not at all).

The checks follow Markdown's own flanking rules so ordinary
prose stays clean: a marker next to whitespace on its inner
side is literal (``2 * 3`` and a ``*`` bullet are not
emphasis), underscores inside a word are literal
(``snake_case`` and ``a__b__c`` are names, not emphasis,
while ``_italic_`` and ``__bold__`` still count), an
underscore run standing alone is a template fill-in blank
(``______``, ``<___>``, ``v___``), not emphasis, a single
``~`` is literal, and a thematic break (``***`` alone on a
line) is not a span. Frontmatter, fenced code blocks,
same-line code spans, HTML comments, and backslash-escaped
markers (``\\*not italic\\*``, ``\\*\\*not bold\\*\\*``) are skipped — emphasis shown
as an example is not emphasis. ``--strict`` turns any issue
into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with
``blockquotes``/``lists``; every Markdown file under it is
scanned), or a single ``.md``/``.markdown`` file. Emphasis
is checked per file: nothing carries across files. Symlinks
are never followed — a symlinked ``PATH``, file, or folder
is refused or skipped — and caches (``__pycache__``,
``.git``, ``.pytest_cache``) are excluded. A file that
cannot be read as UTF-8 is reported as an error on that
file and never stops the rest; a missing path, a
non-Markdown file, or a library with no skill folders is
an error for the whole command. Nothing is written unless
an output file is given, and that write is atomic
(temporary file in the same folder, then rename, keeping
an existing file's permissions), refuses a symlinked
destination, and refuses to overwrite any scanned source
file — a report must never destroy the document it checks.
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
from .images import _mask_code_spans, _mask_comments, _visible_lines
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .validate import SKILL_FILENAME

#: Emphasis kinds, as named on each span.
EMPHASIS_KINDS = ("italic", "bold", "bold_italic", "strikethrough")

_KIND_BY_USE = {1: "italic", 2: "bold", 3: "bold_italic"}

# Empty emphasis on one line: a marker, only whitespace, the
# same marker. Boundaries are checked separately so the
# closing marker of one span and the opening marker of the
# next ('**a** **b**') are not mistaken for an empty span.
_EMPTY_RE = re.compile(
    r"(?P<marker>\*\*\*|\*\*|\*|___|__|_|~~)(?P<inner>[ \t]*)"
    r"(?P=marker)")
_THEMATIC_RE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_BLANK_QUOTE_RE = re.compile(r"^ {0,3}(?:>[ \t]?)+$")
_MARKER_CHARS = "*_~"


@dataclass
class EmphasisIssue:
    """One defect in the emphasis: what, and where."""

    line: int  # 1-based
    kind: str  # unbalanced_emphasis | empty_emphasis
    #            | emphasis_spans_blank_line
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class EmphasisSpan:
    """One Markdown emphasis span in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based line of the opening marker
    end_line: int  # 1-based line of the closing marker
    marker: str  # "*", "**", "***", "_", "__", "___", or "~~"
    kind: str  # italic | bold | bold_italic | strikethrough
    text: str  # plain inner text, whitespace collapsed
    column: int = 1  # 1-based column of the opening marker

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
            "end_line": self.end_line,
            "column": self.column,
            "marker": self.marker,
            "kind": self.kind,
            "text": self.text,
            "words": self.words,
            "empty": self.empty,
        }


@dataclass
class EmphasisFile:
    """One Markdown file's emphasis spans and issues."""

    path: str  # root-relative POSIX path; the file name for one file
    spans: list[EmphasisSpan] = field(default_factory=list)
    issues: list[EmphasisIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "spans": [span.to_dict() for span in self.spans],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class EmphasisReport:
    """Emphasis of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[EmphasisFile] = field(default_factory=list)

    @property
    def spans(self) -> list[EmphasisSpan]:
        return [span for file in self.files for span in file.spans]

    @property
    def issues(self) -> list[EmphasisIssue]:
        return [issue for file in self.files
                for issue in file.issues]

    @property
    def any_issues(self) -> bool:
        return any(file.issues for file in self.files)

    @property
    def summary(self) -> dict:
        spans = self.spans
        return {
            "files": len(self.files),
            "spans": len(spans),
            "bold": sum(1 for span in spans
                        if span.kind == "bold"),
            "italic": sum(1 for span in spans
                          if span.kind == "italic"),
            "bold_italic": sum(1 for span in spans
                               if span.kind == "bold_italic"),
            "strikethrough": sum(
                1 for span in spans
                if span.kind == "strikethrough"),
            "empty": sum(1 for issue in self.issues
                         if issue.kind == "empty_emphasis"),
            "unbalanced": sum(
                1 for issue in self.issues
                if issue.kind == "unbalanced_emphasis"),
            "blank_line_spans": sum(
                1 for issue in self.issues
                if issue.kind == "emphasis_spans_blank_line"),
            "files_without_emphasis": sum(
                1 for file in self.files
                if not file.spans and not file.error),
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


@dataclass
class _Delimiter:
    """One run of marker characters while scanning a file."""

    char: str  # "*", "_", or "~"
    line: int  # 1-based
    start: int  # offset of the run in the joined masked text
    remaining: int  # markers not yet paired
    can_open: bool
    can_close: bool
    column: int = 1
    quiet_unmatched: bool = False  # a fill-in blank, e.g. 'v___' 


def _escaped(text: str, index: int) -> bool:
    """True when *text[index]* is backslash-escaped."""
    backslashes = 0
    index -= 1
    while index >= 0 and text[index] == "\\":
        backslashes += 1
        index -= 1
    return backslashes % 2 == 1


def _flanking(char: str, before: str, after: str) -> tuple[bool, bool]:
    """(can_open, can_close) for a marker run between two chars.

    *before*/*after* are the neighbouring characters, ``""``
    at the edge of the document. A marker with whitespace (or
    nothing) on its inner side cannot open or close that way,
    and an underscore flanked by word characters on both
    sides is part of a name (``snake_case``), never emphasis.
    """
    can_open = bool(after) and not after.isspace()
    can_close = bool(before) and not before.isspace()
    if char == "_":
        before_word = before.isalnum()
        after_word = after.isalnum()
        if before_word and after_word:
            return False, False
        if before_word:
            can_open = False
        if after_word:
            can_close = False
    return can_open, can_close


def _plain_inner(raw: str) -> str:
    """Inner span text: nested markers dropped, space collapsed."""
    text = re.sub(r"[*_~]+", "", raw)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return " ".join(text.split()).strip("`")


def check_emphasis(text: str, *,
                   source: str = "") -> EmphasisFile:
    """The emphasis in one Markdown document, spans checked.

    Each span is tagged with *source*. Unbalanced markers,
    empty emphasis, and spans crossing a blank line are
    issues. Frontmatter, fenced code, same-line code spans,
    HTML comments, and escaped markers are skipped, and
    intraword underscores (``snake_case``) are literal.
    """
    lines = text.splitlines()
    visible = _mask_comments(_visible_lines(lines))
    file = EmphasisFile(path=source)
    # Paragraph breaks: blank lines, quoted blank lines, and
    # masked-out lines (frontmatter/fences) all end a block.
    breaks = set()
    masked: list[str] = []
    for index, raw_line in enumerate(visible):
        if raw_line is None:
            breaks.add(index + 1)
            masked.append("")
            continue
        line = _mask_code_spans(raw_line)
        if _THEMATIC_RE.match(line):
            line = " " * len(line)
        if not line.strip() or _BLANK_QUOTE_RE.match(line):
            breaks.add(index + 1)
        masked.append(line)
    # Empty emphasis first, blanking it out so its markers do
    # not also count as unbalanced.
    for index, line in enumerate(masked):
        chars = list(line)
        for match in _EMPTY_RE.finditer(line):
            marker = match.group("marker")
            if not match.group("inner") and len(marker) == 1:
                continue  # '**' alone is a bold marker, not empty
            if not match.group("inner") and marker.startswith("_"):
                continue  # '____' is a template fill-in blank
            if _escaped(line, match.start()):
                continue
            before = line[match.start() - 1] if match.start() else ""
            after = (line[match.end()]
                     if match.end() < len(line) else "")
            if before.isalnum() or after.isalnum() \
                    or (before and before in _MARKER_CHARS) \
                    or (after and after in _MARKER_CHARS):
                continue
            kind = ("strikethrough" if marker == "~~"
                    else _KIND_BY_USE[len(marker)])
            file.spans.append(EmphasisSpan(
                source=source, line=index + 1, end_line=index + 1,
                column=match.start() + 1,
                marker=marker, kind=kind, text=""))
            shown = match.group(0)
            file.issues.append(EmphasisIssue(
                line=index + 1, kind="empty_emphasis",
                message=f"empty emphasis {shown!r} has nothing "
                        "inside it; give it text or remove the "
                        "markers"))
            for position in range(match.start(), match.end()):
                chars[position] = " "
        masked[index] = "".join(chars)
    joined = "\n".join(masked)
    line_starts = []
    offset = 0
    for line in masked:
        line_starts.append(offset)
        offset += len(line) + 1

    def line_of(position: int) -> int:
        line = 1
        for number, start in enumerate(line_starts, start=1):
            if start > position:
                break
            line = number
        return line

    delimiters: list[_Delimiter] = []
    index = 0
    while index < len(joined):
        char = joined[index]
        if char not in _MARKER_CHARS or _escaped(joined, index):
            index += 1
            continue
        end = index
        while end < len(joined) and joined[end] == char:
            end += 1
        before = joined[index - 1] if index else ""
        after = joined[end] if end < len(joined) else ""
        can_open, can_close = _flanking(char, before, after)
        if char == "~" and end - index < 2:
            can_open = can_close = False  # a single '~' is literal
        quiet = False
        if char == "_":
            run = end - index
            if run >= 4 or (run >= 2 and not before.isalnum()
                            and not after.isalnum()):
                # A template fill-in blank ('______', '<___>',
                # '(planned: __ actual: __)'), not emphasis.
                can_open = can_close = False
            elif run >= 3 and before.isalnum() \
                    and not after.isalnum():
                quiet = True  # 'v___' version blank
        if can_open or can_close:
            line = line_of(index)
            delimiters.append(_Delimiter(
                char=char, line=line, start=index,
                remaining=end - index,
                can_open=can_open, can_close=can_close,
                column=index - line_starts[line - 1] + 1,
                quiet_unmatched=quiet))
        index = end

    stack: list[_Delimiter] = []
    for delimiter in delimiters:
        if delimiter.can_close:
            while delimiter.remaining:
                opener = next(
                    (item for item in reversed(stack)
                     if item.char == delimiter.char
                     and item.remaining),
                    None)
                if opener is None:
                    break
                if delimiter.char == "~":
                    if opener.remaining < 2 \
                            or delimiter.remaining < 2:
                        break
                    use = 2
                elif opener.remaining == 3 \
                        and delimiter.remaining == 3:
                    use = 3
                elif opener.remaining >= 2 \
                        and delimiter.remaining >= 2:
                    use = 2
                else:
                    use = 1
                opener.remaining -= use
                delimiter.remaining -= use
                marker = delimiter.char * use
                kind = ("strikethrough" if delimiter.char == "~"
                        else _KIND_BY_USE[use])
                inner = joined[opener.start + use
                               if opener.remaining == 0
                               else opener.start
                               + opener.remaining + use:
                               delimiter.start]
                file.spans.append(EmphasisSpan(
                    source=source, line=opener.line,
                    end_line=delimiter.line, column=opener.column,
                    marker=marker,
                    kind=kind, text=_plain_inner(inner)))
                if any(opener.line < brk < delimiter.line
                       for brk in breaks):
                    file.issues.append(EmphasisIssue(
                        line=opener.line,
                        kind="emphasis_spans_blank_line",
                        message=f"emphasis {marker!r} opened on "
                                f"line {opener.line} spans a "
                                "blank line before closing on "
                                f"line {delimiter.line}; close "
                                "it inside its paragraph or "
                                "repeat the markers"))
                if opener.remaining == 0:
                    stack.remove(opener)
            if delimiter.remaining and not delimiter.can_open \
                    and not delimiter.quiet_unmatched:
                marker = delimiter.char * min(delimiter.remaining, 3)
                file.issues.append(EmphasisIssue(
                    line=delimiter.line,
                    kind="unbalanced_emphasis",
                    message=f"unbalanced {marker!r} closes "
                            "nothing; add the opening "
                            f"{marker!r} or escape it"))
                delimiter.remaining = 0
        if delimiter.remaining and delimiter.can_open:
            stack.append(delimiter)
    for opener in stack:
        if opener.remaining:
            marker = opener.char * min(opener.remaining, 3)
            file.issues.append(EmphasisIssue(
                line=opener.line, kind="unbalanced_emphasis",
                message=f"unbalanced {marker!r} never closes; "
                        f"add the closing {marker!r} or escape "
                        "it"))
    file.spans.sort(key=lambda span: (span.line, span.column,
                                      span.end_line))
    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _emphasis_file(path: Path, label: str) -> EmphasisFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return EmphasisFile(path=label,
                            error=f"could not read: {exc}")
    file = check_emphasis(text, source=label)
    file.path = label
    return file


def build_emphasis(path: str | Path) -> EmphasisReport:
    """Check emphasis in the file, skill, or library at *path*.

    Per-file read problems are reported on that file and never
    stop the rest. A missing path, a symlinked path, a file
    that is not Markdown, a directory that is neither a skill
    nor a library with skill folders, or a folder with no
    readable Markdown files (only symlinked ones, say) raises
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
        return EmphasisReport(
            path=str(path), kind="file",
            files=[_emphasis_file(root, root.name)])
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
    return EmphasisReport(
        path=str(path), kind=kind,
        files=[_emphasis_file(candidate,
                              candidate.relative_to(root)
                              .as_posix())
               for candidate in candidates])


def render_emphasis(report: EmphasisReport) -> str:
    """The report as text: one section per file, each span with
    its line range, marker, kind, and a preview of its text."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['spans']} span(s), "
             f"{summary['bold']} bold, "
             f"{summary['italic']} italic, "
             f"{summary['bold_italic']} bold+italic, "
             f"{summary['strikethrough']} strikethrough, "
             f"{summary['empty']} empty, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    flags = {"unbalanced_emphasis": "[unbalanced]",
             "empty_emphasis": "[empty]",
             "emphasis_spans_blank_line": "[spans blank line]"}
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.spans)} span(s), "
                     f"{len(file.issues)} issue(s)")
        if not file.spans:
            lines.append("  (no emphasis)")
        for span in file.spans:
            preview = span.text
            if len(preview) > 80:
                preview = preview[:77].rstrip() + "..."
            where = (f"line {span.line}" if span.line == span.end_line
                     else f"lines {span.line}-{span.end_line}")
            line = (f"  {where} {span.marker} {preview!r} "
                    f"[{span.kind.replace('_', '+')}]")
            if span.empty:
                line += " [empty]"
            lines.append(line)
        for issue in file.issues:
            lines.append(f"  issue line {issue.line} "
                         f"{flags[issue.kind]}: {issue.message}")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: EmphasisReport, destination: Path) -> bool:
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


def write_emphasis(report: EmphasisReport,
                   output: str | Path, *,
                   as_json: bool = False) -> Path:
    """Write *report* to *output* atomically; return the file.

    Text by default, the ``--json`` shape with *as_json*.
    Parent folders are created and an existing file is
    overwritten, keeping its permissions; a symlinked
    destination is refused — symlinks are never followed —
    and so is any destination that is one of the scanned
    source files. The write goes to a temporary file in the
    same folder and is renamed over the destination, so a
    failure never leaves a half-written report. Raises
    :class:`SkillpackError` on refusal or write failure.
    """
    destination = Path(output).expanduser()
    if destination.is_symlink():
        raise SkillpackError(
            f"refusing to write through a symlink: {output}")
    if _is_source(report, destination):
        raise SkillpackError(
            f"refusing to overwrite a scanned source file: {output}")
    text = (json.dumps(report.to_dict(), indent=2) + "\n" if as_json
            else render_emphasis(report))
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
