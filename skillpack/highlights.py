"""Inventory Markdown highlights and check span health.

``emphasis`` and ``strikethrough`` look at the marked-up
words in prose, but nothing looks at the highlighted
ones — the ``==key point==`` a writer marked to stand out,
where one missing equals sign leaves the markers standing
as literal text (or pairs with some later ``==`` and
highlights half the paragraph). ``highlights`` is that
close look, over every Markdown file under a skill folder
or a library directory (or one single Markdown file)::

    skills/alpha (skill): 2 file(s), 4 span(s), 3 double, 1 longer, 1 empty, 3 issue(s), 0 error(s)
    SKILL.md — 4 span(s), 3 issue(s)
      line 9 == 'key point' [double]
      line 11 == '' [double] [empty]
      issue line 11 [empty]: empty highlight '== ==' has nothing inside it; give it text or remove the markers
      issue line 13 [unbalanced]: unbalanced '==' never closes; add the closing '==' or escape it

Spans are ``==text==``, each listed with its line range,
column, marker, kind, and text. Nesting works as renderers
treat it: ``==outer ==inner== outer==`` is two spans, and
highlighted text may sit inside a word
(``un==marked==done``) or wrap across a line break inside
its paragraph. Defects are reported as issues with line
numbers: a marker that never pairs up
(``unbalanced_highlight`` — ``==key point`` with no close,
or a stray closer such as ``key point==``), a span with
nothing inside it (``empty_highlight`` — ``====`` standing
alone, or ``== ==``), a span that crosses a blank line
(``highlight_spans_blank_line`` — renderers end the
paragraph there, so the markers usually pair with
something unintended or not at all), markers with a space
against the text (``spaced_highlight`` — ``== key==``,
``==key ==``, and ``== key ==`` render as literal equals
signs in strict renderers), and a marker run longer than
two equals signs (``overlong_highlight_marker`` —
``===key===``, where exactly ``==`` is the portable
spelling; ``====`` standing alone is an empty span, not an
overlong one).

A single ``=`` is always left alone: an assignment or
comparison (``x = 1``, ``a = b``), a setext heading
underline (a line of nothing but equals signs under a
title), and any other lone equals sign are not highlights
and never pair up. Ordinary double equals stay clean too,
by a stated rule: an unpaired ``==`` with spaces on both
sides and a word before it on the line is a comparison
(``a == b``, and the strict ``a === b``), not a highlight
missing its close, and an operator spelling such as
``!==``, ``<==``, or ``==>`` is code, not markup — a
spaced pair (``== key ==``) is still a spaced highlight,
because comparisons need no closing marker. Frontmatter,
fenced code blocks, inline code (including code inside a
highlighted span, which stays part of the span's text),
HTML comments, link destinations and other URLs, and
backslash-escaped equals signs (``\\==not marked\\==``)
are skipped — a highlight shown as an example is not a
highlight. ``--strict`` turns any issue into exit 1 for
CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with
``math``/``strikethrough``; every Markdown file under it
is scanned), or a single ``.md``/``.markdown`` file.
Highlights are checked per file: nothing carries across
files. Symlinks are never followed — a symlinked ``PATH``,
file, or folder is refused or skipped — and caches
(``__pycache__``, ``.git``, ``.pytest_cache``) are
excluded. A file that cannot be read as UTF-8 is reported
as an error on that file and never stops the rest; a
missing path, a non-Markdown file, or a library with no
skill folders is an error for the whole command. Nothing
is written unless an output file is given, and that write
is atomic (temporary file in the same folder, then
rename, keeping an existing file's permissions), refuses
a symlinked destination, and refuses to overwrite any
scanned source file — a report must never destroy the
document it checks.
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
from .images import _visible_lines
from .inlinecode import _escaped, _span_ranges
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .strikethrough import _blank, _mask_comments_outside_code
from .validate import SKILL_FILENAME

#: Span kinds, by marker-run length, as named on each span.
HIGHLIGHT_KINDS = ("double", "longer")

_BLANK_QUOTE_RE = re.compile(r"^ {0,3}(?:>[ \t]?)+$")
# A line of nothing but equals signs is a setext heading
# underline (or a rule of equals signs), never a highlight.
_SETEXT_RE = re.compile(r"^ {0,3}(?:>[ \t]?)*=+[ \t]*$")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")
# URL-bearing places where an equals sign is part of an
# address or a query string, not prose: link/image
# destinations, reference definitions (not footnote
# definitions, whose text is prose), href/src/action/title
# values, autolinks, and bare URLs. Group 1, where present,
# is the part to blank; link text stays checked, so
# ``[==key==](url)`` still counts its highlight.
_MASK_RES = (
    re.compile(r"\b(?:href|src|action|title)[ \t]*=[ \t]*"
               r"(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.IGNORECASE),
    re.compile(r"\]\(\s*(<[^>\n]*>|[^\s)]+)"),
    re.compile(r"(?m)^ {0,3}\[(?!\^)[^\]\n]+\]:.*$"),
    re.compile(r"<[A-Za-z][A-Za-z0-9+.-]{1,31}:[^<>\s]*>"),
    re.compile(r"<[^<>\s]+@[^<>\s]+>"),
    re.compile(r"\b(?:https?|ftp)://[^\s<>()\[\]{}|\"']+"),
    re.compile(r"\bwww\.[^\s<>()\[\]{}|\"']+"),
)
# Neighbours that let a spaced marker still read as an opener
# or a closer: "== key==" after a bracket, "==key ==." before
# sentence punctuation.
_OPEN_BEFORE = "([{\"'<*_`>|-"
_CLOSE_AFTER = ")]}.,;:!?\"'>|*_`"


def _kind(equals: int) -> str:
    return "double" if equals == 2 else "longer"


def _shown(equals: int) -> str:
    """A marker run as shown in a message, capped when huge."""
    if equals > 10:
        return "=" * 10 + "…"
    return "=" * equals


@dataclass
class HighlightIssue:
    """One defect in the highlights: what, and where."""

    line: int  # 1-based
    kind: str  # unbalanced_highlight | empty_highlight
    #            | highlight_spans_blank_line
    #            | spaced_highlight
    #            | overlong_highlight_marker
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class HighlightSpan:
    """One Markdown highlight span in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based line of the opening marker
    end_line: int  # 1-based line of the closing marker
    column: int  # 1-based column of the opening marker
    marker: str  # "==", or a longer run of equals signs
    text: str  # plain inner text, whitespace collapsed

    @property
    def kind(self) -> str:
        return _kind(len(self.marker))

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
class HighlightsFile:
    """One Markdown file's highlight spans and issues."""

    path: str  # root-relative POSIX path; the file name for one file
    spans: list[HighlightSpan] = field(default_factory=list)
    issues: list[HighlightIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "spans": [span.to_dict() for span in self.spans],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class HighlightsReport:
    """Highlights of one file, one skill, or a library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[HighlightsFile] = field(default_factory=list)

    @property
    def spans(self) -> list[HighlightSpan]:
        return [span for file in self.files for span in file.spans]

    @property
    def issues(self) -> list[HighlightIssue]:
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
            "double": sum(1 for span in spans
                          if span.kind == "double"),
            "longer": sum(1 for span in spans
                          if span.kind == "longer"),
            "empty": sum(1 for issue in self.issues
                         if issue.kind == "empty_highlight"),
            "unbalanced": sum(
                1 for issue in self.issues
                if issue.kind == "unbalanced_highlight"),
            "blank_line_spans": sum(
                1 for issue in self.issues
                if issue.kind == "highlight_spans_blank_line"),
            "spaced": sum(
                1 for issue in self.issues
                if issue.kind == "spaced_highlight"),
            "overlong": sum(
                1 for issue in self.issues
                if issue.kind == "overlong_highlight_marker"),
            "files_without_highlights": sum(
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
class _Run:
    """One run of equals signs while scanning a file."""

    start: int  # offset in the joined masked text
    end: int  # offset just past the run
    line: int  # 1-based
    column: int  # 1-based
    before: str  # neighbouring character, "" at the edge
    after: str
    remaining: int  # equals signs not yet paired
    can_open: bool = False
    can_close: bool = False
    paired: bool = False
    overlong_reported: bool = False

    @property
    def length(self) -> int:
        return self.end - self.start


def _mask_non_prose(text: str) -> str:
    """Blank code spans and URL-bearing places in *text*.

    Comments are already blanked by the caller (a comment
    shown as inline code is text, so comments go first, with
    code spans protected). What remains is prose plus HTML
    markup, where highlights count — except inside a URL,
    where an equals sign is part of the address.
    """
    text = _blank(text, _span_ranges(text))
    for pattern in _MASK_RES:
        ranges = []
        for match in pattern.finditer(text):
            group = 1 if match.lastindex else 0
            ranges.append(match.span(group))
        text = _blank(text, ranges)
    return text


def _plain_inner(raw: str) -> str:
    """Inner span text: nested markup dropped, space collapsed.

    Code inside the span keeps its text (the backticks go),
    a link keeps its link text, an image its alt text, and
    HTML comments and tags go entirely.
    """
    text = _COMMENT_RE.sub("", raw)
    text = re.sub(r"(?m)^[ \t]*(?:>[ \t]?)+", "", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = _TAG_RE.sub("", text)
    text = re.sub(r"[*_~`]+", "", text)
    # Nested highlight markers go; a single "=" is text.
    text = re.sub(r"={2,}", "", text)
    return " ".join(text.split())


def check_highlights(text: str, *,
                     source: str = "") -> HighlightsFile:
    """The highlights in one Markdown document, spans checked.

    Each span is tagged with *source*. Unbalanced markers,
    empty spans, spans crossing a blank line, spaced
    markers, and overlong marker runs are issues.
    Frontmatter, fenced code, inline code, HTML comments,
    URLs, and escaped equals signs are skipped, and a
    single ``=``, a setext heading underline, and an
    unpaired spaced comparison are literal.
    """
    lines = text.splitlines()
    visible = _visible_lines(lines)
    file = HighlightsFile(path=source)
    # Paragraph breaks: blank lines, quoted blank lines, and
    # masked-out lines (frontmatter/fences) all end a block.
    # Masked-out lines keep their length as spaces so offsets
    # in the joined text still line up with the original. A
    # setext underline is blanked the same way: it is heading
    # furniture, and a highlight never spans across it. Only
    # a line of equals signs under a paragraph line is an
    # underline, though — one after a blank line can still
    # open (or close) a highlight.
    breaks = set()
    base: list[str] = []
    for index, raw_line in enumerate(visible):
        previous = visible[index - 1] if index else None
        setext = raw_line is not None \
            and _SETEXT_RE.match(raw_line) \
            and previous is not None and previous.strip() \
            and not _BLANK_QUOTE_RE.match(previous)
        if raw_line is None or setext:
            breaks.add(index + 1)
            base.append(" " * len(lines[index]))
            continue
        if not raw_line.strip() \
                or _BLANK_QUOTE_RE.match(raw_line):
            breaks.add(index + 1)
        base.append(raw_line)
    joined_base = "\n".join(base)
    joined = _mask_non_prose(
        _mask_comments_outside_code(joined_base))
    line_starts = []
    offset = 0
    for line in base:
        line_starts.append(offset)
        offset += len(line) + 1

    def line_of(position: int) -> int:
        line = 1
        for number, start in enumerate(line_starts, start=1):
            if start > position:
                break
            line = number
        return line

    # Every unescaped run of two or more equals signs in the
    # prose. A single "=" is never a highlight marker, so it
    # is not even collected: assignments, comparisons, and
    # setext underlines stay exactly as written. Operator
    # spellings ("!==", "<==", and a spaced "==>") are code,
    # not markup, and are skipped the same way.
    runs: list[_Run] = []
    index = 0
    while index < len(joined):
        if joined[index] != "=" or _escaped(joined, index):
            index += 1
            continue
        end = index
        while end < len(joined) and joined[end] == "=":
            end += 1
        before = joined[index - 1] if index else ""
        after = joined[end] if end < len(joined) else ""
        if end - index >= 2 \
                and before not in ("!", "<", ">") and not (
                after == ">" and (not before
                                  or before.isspace()
                                  or before in _OPEN_BEFORE)):
            line = line_of(index)
            runs.append(_Run(
                start=index, end=end, line=line,
                column=index - line_starts[line - 1] + 1,
                before=before, after=after,
                remaining=end - index))
        index = end

    def add_span(opener: _Run, closer: _Run, use: int) -> None:
        raw = joined_base[opener.end:closer.start]
        plain = _plain_inner(raw)
        marker = "=" * use
        file.spans.append(HighlightSpan(
            source=source, line=opener.line,
            end_line=closer.line, column=opener.column,
            marker=marker, text=plain))
        if not plain:
            shown = marker + raw + marker
            if len(shown) > 24:
                shown = marker + "…" + marker
            file.issues.append(HighlightIssue(
                line=opener.line, kind="empty_highlight",
                message=f"empty highlight {shown!r} has "
                        "nothing inside it; give it text or "
                        "remove the markers"))
        elif raw[:1].isspace() or raw[-1:].isspace():
            file.issues.append(HighlightIssue(
                line=opener.line, kind="spaced_highlight",
                message=f"highlight {marker!r} opened on "
                        f"line {opener.line} has a space "
                        "against its text, so strict renderers "
                        "leave the equals signs standing; hug "
                        "the text, as in "
                        f"{marker + plain[:40] + marker!r}"))
        if any(opener.line < brk < closer.line
               for brk in breaks):
            file.issues.append(HighlightIssue(
                line=opener.line,
                kind="highlight_spans_blank_line",
                message=f"highlight {marker!r} opened on "
                        f"line {opener.line} spans a blank "
                        "line before closing on line "
                        f"{closer.line}; close it inside its "
                        "paragraph or repeat the markers"))

    def report_overlong(run: _Run) -> None:
        if run.length > 2 and not run.overlong_reported:
            run.overlong_reported = True
            file.issues.append(HighlightIssue(
                line=run.line,
                kind="overlong_highlight_marker",
                message=f"highlight marker "
                        f"{_shown(run.length)!r} is longer "
                        "than '=='; use exactly '==' on each "
                        "side"))

    def spaced_only(run: _Run) -> bool:
        """True when *run* hugs no text on either side.

        Such a marker can still pair as a spaced highlight,
        but left unpaired after a word it is a comparison
        (``a == b``), which needs no closing marker.
        """
        return bool(run.before) and run.before.isspace() \
            and bool(run.after) and run.after.isspace()

    # A run of four or more equals signs standing alone
    # between non-word characters is an empty span ('===='),
    # not an opener waiting for a closer. Exactly four is
    # the empty pair; any other length is overlong as well.
    # (A run alone on its line is a setext underline and was
    # already masked.)
    doubles: list[_Run] = []
    for run in runs:
        if run.length >= 4 and not run.before.isalnum() \
                and not run.after.isalnum():
            marker = _shown(run.length)
            file.spans.append(HighlightSpan(
                source=source, line=run.line, end_line=run.line,
                column=run.column, marker="=" * run.length,
                text=""))
            file.issues.append(HighlightIssue(
                line=run.line, kind="empty_highlight",
                message=f"empty highlight {marker!r} has "
                        "nothing inside it; give it text or "
                        "remove the markers"))
            if run.length != 4:
                report_overlong(run)
        else:
            tight_open = bool(run.after) \
                and not run.after.isspace()
            tight_close = bool(run.before) \
                and not run.before.isspace()
            # Only exactly "==" may be spaced: a spaced
            # "===" is the strict-equality operator, and a
            # spaced overlong run is code, not markup.
            spaced_open = run.length == 2 and bool(run.after) \
                and run.after.isspace() and (
                    not run.before or run.before.isspace()
                    or run.before in _OPEN_BEFORE)
            spaced_close = run.length == 2 and bool(run.before) \
                and run.before.isspace() and (
                    not run.after or run.after.isspace()
                    or run.after in _CLOSE_AFTER)
            run.can_open = tight_open or spaced_open
            run.can_close = tight_close or spaced_close
            doubles.append(run)

    stack: list[_Run] = []
    for run in doubles:
        if run.can_close:
            while run.remaining >= 2:
                opener = next(
                    (item for item in reversed(stack)
                     if item.remaining >= 2),
                    None)
                if opener is None:
                    break
                use = max(2, min(opener.remaining,
                                 run.remaining))
                opener.remaining -= use
                run.remaining -= use
                opener.paired = run.paired = True
                report_overlong(opener)
                report_overlong(run)
                add_span(opener, run, use)
                if opener.remaining < 2:
                    stack.remove(opener)
            if run.remaining >= 2 and not run.can_open \
                    and not spaced_only(run):
                file.issues.append(HighlightIssue(
                    line=run.line,
                    kind="unbalanced_highlight",
                    message=f"unbalanced "
                            f"{_shown(run.remaining)!r} closes "
                            "nothing; add the opening '==' or "
                            "escape it"))
                report_overlong(run)
                run.remaining = 0
        if run.remaining >= 2 and run.can_open:
            stack.append(run)
    for opener in stack:
        if opener.remaining >= 2 and not spaced_only(opener):
            file.issues.append(HighlightIssue(
                line=opener.line,
                kind="unbalanced_highlight",
                message=f"unbalanced "
                        f"{_shown(opener.remaining)!r} never "
                        "closes; add the closing '==' or "
                        "escape it"))
            report_overlong(opener)

    file.spans.sort(key=lambda span: (span.line, span.column,
                                      span.end_line))
    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _highlights_file(path: Path, label: str) -> HighlightsFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return HighlightsFile(path=label,
                              error=f"could not read: {exc}")
    file = check_highlights(text, source=label)
    file.path = label
    return file


def build_highlights(path: str | Path) -> HighlightsReport:
    """Check highlights in the file, skill, or library at *path*.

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
        return HighlightsReport(
            path=str(path), kind="file",
            files=[_highlights_file(root, root.name)])
    if not root.is_dir():
        raise SkillpackError(f"no such file or directory: {path}")
    if (root / SKILL_FILENAME).is_file():
        kind = "skill"
    elif any(not child.name.startswith(".")
             and not child.is_symlink()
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
    return HighlightsReport(
        path=str(path), kind=kind,
        files=[_highlights_file(candidate,
                                candidate.relative_to(root)
                                .as_posix())
               for candidate in candidates])


def render_highlights(report: HighlightsReport) -> str:
    """The report as text: one section per file, each span with
    its line range, marker, kind, and a preview of its text."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['spans']} span(s), "
             f"{summary['double']} double, "
             f"{summary['longer']} longer, "
             f"{summary['empty']} empty, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    flags = {"unbalanced_highlight": "[unbalanced]",
             "empty_highlight": "[empty]",
             "highlight_spans_blank_line":
                 "[spans blank line]",
             "spaced_highlight": "[spaced]",
             "overlong_highlight_marker":
                 "[overlong marker]"}
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.spans)} span(s), "
                     f"{len(file.issues)} issue(s)")
        if not file.spans:
            lines.append("  (no highlights)")
        for span in file.spans:
            preview = span.text
            if len(preview) > 80:
                preview = preview[:77].rstrip() + "..."
            where = (f"line {span.line}"
                     if span.line == span.end_line
                     else f"lines {span.line}-{span.end_line}")
            line = (f"  {where} {span.marker} {preview!r} "
                    f"[{span.kind}]")
            if span.empty:
                line += " [empty]"
            lines.append(line)
        for issue in file.issues:
            lines.append(f"  issue line {issue.line} "
                         f"{flags[issue.kind]}: {issue.message}")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: HighlightsReport,
               destination: Path) -> bool:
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


def write_highlights(report: HighlightsReport,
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
    text = (json.dumps(report.to_dict(), indent=2) + "\n"
            if as_json else render_highlights(report))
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
