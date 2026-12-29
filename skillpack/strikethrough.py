"""Inventory Markdown strikethrough and check span health.

``emphasis`` counts ``~~old way~~`` as one kind among many,
but nothing looks closely at the struck text itself — the
superseded instruction a writer crossed out instead of
deleting, where one missing tilde leaves the old step
standing as if it were current. ``strikethrough`` is that
close look, over every Markdown file under a skill folder
or a library directory (or one single Markdown file)::

    skills/alpha (skill): 2 file(s), 5 span(s), 3 double, 1 single, 0 longer, 1 empty, 3 issue(s), 0 error(s)
    SKILL.md — 5 span(s), 3 issue(s)
      line 9 ~~ 'old way' [double]
      line 11 ~ 'older way' [single]
      line 13 ~~ '' [double] [empty]
      issue line 11 [single tilde]: single-tilde strikethrough '~older way~' is not portable; use '~~older way~~'
      issue line 13 [empty]: empty strikethrough '~~ ~~' has nothing inside it; give it text or remove the markers
      issue line 15 [unbalanced]: unbalanced '~~' never closes; add the closing '~~' or escape it

Spans are ``~~text~~``, each listed with its line range,
column, marker, kind, and text. Nesting works as renderers
treat it: ``~~outer ~~inner~~ outer~~`` is two spans, and
struck text may sit inside a word (``un~~struck~~done``).
Defects are reported as issues with line numbers: a marker
that never pairs up (``unbalanced_strikethrough`` —
``~~old`` with no close, or a stray closer such as
``old~~``), a span with nothing inside it
(``empty_strikethrough`` — ``~~~~`` standing alone, or
``~~ ~~``), a span that crosses a blank line
(``strikethrough_spans_blank_line`` — renderers end the
paragraph there, so the markers usually pair with something
unintended or not at all), markers with a space against the
text (``spaced_strikethrough`` — ``~~ old~~``, ``~~old ~~``,
and ``~~ old ~~`` render as literal tildes in strict
renderers), a marker run longer than two tildes
(``overlong_strikethrough_marker`` — ``~~~old~~~`` inline,
where exactly ``~~`` is the portable spelling), and a
paired single tilde (``single_tilde_strikethrough`` —
``~old~`` on one line, hugging a word that starts with a
letter: some renderers strike it, some show a subscript,
some leave the tildes standing, so ``~~old~~`` is the
spelling that travels).

Ordinary tildes stay clean: an approximation (``~10s``,
``about ~50%``, ``~5 to ~10``), a range (``5~10``), a home
path (``~/bin``), a subscript inside a word (``H~2~O``), and
a lone ``~`` are not strikethrough, and neither is a
``~~~`` fence. Frontmatter, fenced code blocks, inline code
(including code inside a struck span, which stays part of
the span's text), HTML comments, link destinations and
other URLs, and backslash-escaped tildes (``\\~~not
struck\\~~``) are skipped — strikethrough shown as an
example is not strikethrough. ``--strict`` turns any issue
into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with
``entities``/``emphasis``; every Markdown file under it is
scanned), or a single ``.md``/``.markdown`` file.
Strikethrough is checked per file: nothing carries across
files. Symlinks are never followed — a symlinked ``PATH``,
file, or folder is refused or skipped — and caches
(``__pycache__``, ``.git``, ``.pytest_cache``) are excluded.
A file that cannot be read as UTF-8 is reported as an error
on that file and never stops the rest; a missing path, a
non-Markdown file, or a library with no skill folders is an
error for the whole command. Nothing is written unless an
output file is given, and that write is atomic (temporary
file in the same folder, then rename, keeping an existing
file's permissions), refuses a symlinked destination, and
refuses to overwrite any scanned source file — a report
must never destroy the document it checks.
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
from .validate import SKILL_FILENAME

#: Span kinds, by marker-run length, as named on each span.
STRIKETHROUGH_KINDS = ("single", "double", "longer")

_BLANK_QUOTE_RE = re.compile(r"^ {0,3}(?:>[ \t]?)+$")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")
# URL-bearing places where a tilde is part of an address, not
# prose: link/image destinations, reference definitions (not
# footnote definitions, whose text is prose), href/src/action
# values, autolinks, and bare URLs. Group 1, where present,
# is the part to blank; link text and titles stay checked.
_MASK_RES = (
    re.compile(r"\b(?:href|src|action)\s*=\s*"
               r"(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.IGNORECASE),
    re.compile(r"\]\(\s*(<[^>\n]*>|[^\s)]+)"),
    re.compile(r"(?m)^ {0,3}\[(?!\^)[^\]\n]+\]:[ \t]*"
               r"(<[^>\n]*>|\S+)"),
    re.compile(r"<[A-Za-z][A-Za-z0-9+.-]{1,31}:[^<>\s]*>"),
    re.compile(r"<[^<>\s]+@[^<>\s]+>"),
    re.compile(r"\b(?:https?|ftp)://[^\s<>()\[\]{}|\"']+"),
    re.compile(r"\bwww\.[^\s<>()\[\]{}|\"']+"),
)
# Neighbours that let a spaced marker still read as an opener
# or a closer: "~~ old~~" after a bracket, "~~old ~~." before
# sentence punctuation.
_OPEN_BEFORE = "([{\"'<*_`>|-"
_CLOSE_AFTER = ")]}.,;:!?\"'>|*_`"
# A single tilde only counts when it hugs a word in ordinary
# prose punctuation: "(~old~)," yes; "~/bin", "5~10", and
# "H~2~O" never.
_SINGLE_OPEN_BEFORE = "([{\"'<*_`>|#-:;.,!?"
_SINGLE_CLOSE_AFTER = ")]}.,;:!?\"'>|*_`"


def _kind(tildes: int) -> str:
    return {1: "single", 2: "double"}.get(tildes, "longer")


def _shown(tildes: int) -> str:
    """A marker run as shown in a message, capped when huge."""
    if tildes > 10:
        return "~" * 10 + "…"
    return "~" * tildes


@dataclass
class StrikethroughIssue:
    """One defect in the strikethrough: what, and where."""

    line: int  # 1-based
    kind: str  # unbalanced_strikethrough | empty_strikethrough
    #            | strikethrough_spans_blank_line
    #            | spaced_strikethrough
    #            | single_tilde_strikethrough
    #            | overlong_strikethrough_marker
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class StrikethroughSpan:
    """One Markdown strikethrough span in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based line of the opening marker
    end_line: int  # 1-based line of the closing marker
    column: int  # 1-based column of the opening marker
    marker: str  # "~", "~~", or a longer run of tildes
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
class StrikethroughFile:
    """One Markdown file's strikethrough spans and issues."""

    path: str  # root-relative POSIX path; the file name for one file
    spans: list[StrikethroughSpan] = field(default_factory=list)
    issues: list[StrikethroughIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "spans": [span.to_dict() for span in self.spans],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class StrikethroughReport:
    """Strikethrough of one file, one skill, or a library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[StrikethroughFile] = field(default_factory=list)

    @property
    def spans(self) -> list[StrikethroughSpan]:
        return [span for file in self.files for span in file.spans]

    @property
    def issues(self) -> list[StrikethroughIssue]:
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
            "single": sum(1 for span in spans
                          if span.kind == "single"),
            "double": sum(1 for span in spans
                          if span.kind == "double"),
            "longer": sum(1 for span in spans
                          if span.kind == "longer"),
            "empty": sum(1 for issue in self.issues
                         if issue.kind == "empty_strikethrough"),
            "unbalanced": sum(
                1 for issue in self.issues
                if issue.kind == "unbalanced_strikethrough"),
            "blank_line_spans": sum(
                1 for issue in self.issues
                if issue.kind
                == "strikethrough_spans_blank_line"),
            "spaced": sum(
                1 for issue in self.issues
                if issue.kind == "spaced_strikethrough"),
            "single_tilde": sum(
                1 for issue in self.issues
                if issue.kind == "single_tilde_strikethrough"),
            "overlong": sum(
                1 for issue in self.issues
                if issue.kind
                == "overlong_strikethrough_marker"),
            "files_without_strikethrough": sum(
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
    """One run of tildes while scanning a file."""

    start: int  # offset in the joined masked text
    end: int  # offset just past the run
    line: int  # 1-based
    column: int  # 1-based
    before: str  # neighbouring character, "" at the edge
    after: str
    remaining: int  # tildes not yet paired
    can_open: bool = False
    can_close: bool = False
    paired: bool = False
    overlong_reported: bool = False

    @property
    def length(self) -> int:
        return self.end - self.start


def _blank(text: str, ranges: list[tuple[int, int]]) -> str:
    """*text* with each (start, end) range blanked, newlines kept."""
    chars = list(text)
    for start, end in ranges:
        for position in range(start, end):
            if chars[position] != "\n":
                chars[position] = " "
    return "".join(chars)


def _mask_comments_outside_code(text: str) -> str:
    """Blank HTML comments, keeping ones shown inside code.

    A comment written as inline code (`` `<!-- marker -->` ``)
    is text a reader copies, not a comment. An unclosed
    comment runs to the end of the file, as renderers treat
    it. Newlines are kept so line numbers hold.
    """
    spans = _span_ranges(text)
    ranges = []
    index = 0
    while True:
        start = text.find("<!--", index)
        if start == -1:
            break
        if any(span_start <= start < span_end
               for span_start, span_end in spans):
            index = start + 4
            continue
        end = text.find("-->", start + 4)
        stop = len(text) if end == -1 else end + 3
        ranges.append((start, stop))
        index = stop
    return _blank(text, ranges)


def _mask_non_prose(text: str) -> str:
    """Blank code spans and URL-bearing places in *text*.

    Comments are already blanked by the caller (a comment
    shown as inline code is text, so comments go first, with
    code spans protected). What remains is prose plus HTML
    markup, where strikethrough counts — except inside a
    URL, where a tilde is part of the address.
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
    return " ".join(text.split())


def check_strikethrough(text: str, *,
                        source: str = "") -> StrikethroughFile:
    """The strikethrough in one Markdown document, spans checked.

    Each span is tagged with *source*. Unbalanced markers,
    empty spans, spans crossing a blank line, spaced markers,
    overlong marker runs, and paired single tildes are
    issues. Frontmatter, fenced code, inline code, HTML
    comments, URLs, and escaped tildes are skipped, and an
    approximation, range, home path, or intraword subscript
    tilde is literal.
    """
    lines = text.splitlines()
    visible = _visible_lines(lines)
    file = StrikethroughFile(path=source)
    # Paragraph breaks: blank lines, quoted blank lines, and
    # masked-out lines (frontmatter/fences) all end a block.
    # Masked-out lines keep their length as spaces so offsets
    # in the joined text still line up with the original.
    breaks = set()
    base: list[str] = []
    for index, raw_line in enumerate(visible):
        if raw_line is None:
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

    # Every unescaped tilde run in the prose.
    runs: list[_Run] = []
    index = 0
    while index < len(joined):
        if joined[index] != "~" or _escaped(joined, index):
            index += 1
            continue
        end = index
        while end < len(joined) and joined[end] == "~":
            end += 1
        line = line_of(index)
        runs.append(_Run(
            start=index, end=end, line=line,
            column=index - line_starts[line - 1] + 1,
            before=joined[index - 1] if index else "",
            after=joined[end] if end < len(joined) else "",
            remaining=end - index))
        index = end

    paired_ranges: list[tuple[int, int]] = []

    def add_span(opener: _Run, closer: _Run, use: int) -> None:
        raw = joined_base[opener.end:closer.start]
        plain = _plain_inner(raw)
        marker = "~" * use
        file.spans.append(StrikethroughSpan(
            source=source, line=opener.line,
            end_line=closer.line, column=opener.column,
            marker=marker, text=plain))
        paired_ranges.append((opener.start, closer.end))
        if not plain:
            shown = marker + raw + marker
            if len(shown) > 24:
                shown = marker + "…" + marker
            file.issues.append(StrikethroughIssue(
                line=opener.line, kind="empty_strikethrough",
                message=f"empty strikethrough {shown!r} has "
                        "nothing inside it; give it text or "
                        "remove the markers"))
        elif raw[:1].isspace() or raw[-1:].isspace():
            file.issues.append(StrikethroughIssue(
                line=opener.line, kind="spaced_strikethrough",
                message=f"strikethrough {marker!r} opened on "
                        f"line {opener.line} has a space "
                        "against its text, so strict renderers "
                        "leave the tildes standing; hug the "
                        f"text, as in {marker + plain[:40] + marker!r}"))
        if any(opener.line < brk < closer.line
               for brk in breaks):
            file.issues.append(StrikethroughIssue(
                line=opener.line,
                kind="strikethrough_spans_blank_line",
                message=f"strikethrough {marker!r} opened on "
                        f"line {opener.line} spans a blank "
                        "line before closing on line "
                        f"{closer.line}; close it inside its "
                        "paragraph or repeat the markers"))

    def report_overlong(run: _Run) -> None:
        if run.length > 2 and not run.overlong_reported:
            run.overlong_reported = True
            file.issues.append(StrikethroughIssue(
                line=run.line,
                kind="overlong_strikethrough_marker",
                message=f"strikethrough marker "
                        f"{_shown(run.length)!r} is longer "
                        "than '~~'; use exactly '~~' on each "
                        "side"))

    # A run of four or more tildes standing alone between
    # non-word characters is an empty span ('~~~~'), not an
    # opener waiting for a closer. (At the start of a line a
    # run that long is a code fence and already masked.)
    doubles: list[_Run] = []
    for run in runs:
        if run.length >= 4 and not run.before.isalnum() \
                and not run.after.isalnum():
            marker = _shown(run.length)
            file.spans.append(StrikethroughSpan(
                source=source, line=run.line, end_line=run.line,
                column=run.column, marker="~" * run.length,
                text=""))
            paired_ranges.append((run.start, run.end))
            file.issues.append(StrikethroughIssue(
                line=run.line, kind="empty_strikethrough",
                message=f"empty strikethrough {marker!r} has "
                        "nothing inside it; give it text or "
                        "remove the markers"))
        elif run.length >= 2:
            tight_open = bool(run.after) \
                and not run.after.isspace()
            tight_close = bool(run.before) \
                and not run.before.isspace()
            spaced_open = bool(run.after) \
                and run.after.isspace() and (
                    not run.before or run.before.isspace()
                    or run.before in _OPEN_BEFORE)
            spaced_close = bool(run.before) \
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
            if run.remaining >= 2 and not run.can_open:
                file.issues.append(StrikethroughIssue(
                    line=run.line,
                    kind="unbalanced_strikethrough",
                    message=f"unbalanced "
                            f"{_shown(run.remaining)!r} closes "
                            "nothing; add the opening '~~' or "
                            "escape it"))
                run.remaining = 0
        if run.remaining >= 2 and run.can_open:
            stack.append(run)
    for opener in stack:
        if opener.remaining >= 2:
            file.issues.append(StrikethroughIssue(
                line=opener.line,
                kind="unbalanced_strikethrough",
                message=f"unbalanced "
                        f"{_shown(opener.remaining)!r} never "
                        "closes; add the closing '~~' or "
                        "escape it"))

    # Paired single tildes, defined narrowly so ordinary
    # tildes stay clean: same line, the opener hugging a word
    # that starts with a letter after prose punctuation, the
    # closer hugging the word's end before prose punctuation,
    # no other tilde or table/equation furniture between, and
    # not already inside a double-tilde span. An unpaired
    # single tilde is an approximation or a path, never an
    # issue on its own.
    singles = [run for run in runs if run.length == 1
               and not any(start <= run.start < end
                           for start, end in paired_ranges)]
    position = 0
    while position < len(singles):
        opener = singles[position]
        opens = (not opener.before or opener.before.isspace()
                 or opener.before in _SINGLE_OPEN_BEFORE) \
            and opener.after.isalpha()
        closer = None
        if opens and position + 1 < len(singles):
            # Only the next single tilde can close the span:
            # a tilde in between (an approximation, say) means
            # this opener was never strikethrough at all.
            later = singles[position + 1]
            inner = joined_base[opener.end:later.start]
            if later.line == opener.line and not any(
                    run.length >= 2
                    and opener.end <= run.start < later.start
                    for run in runs) and not any(
                    char in inner for char in "|<>=") and (
                    later.before.isalnum()
                    or later.before in ".!?%") and (
                    not later.after or later.after.isspace()
                    or later.after in _SINGLE_CLOSE_AFTER):
                closer = later
        if closer is None:
            position += 1
            continue
        raw = joined_base[opener.end:closer.start]
        plain = _plain_inner(raw)
        file.spans.append(StrikethroughSpan(
            source=source, line=opener.line,
            end_line=closer.line, column=opener.column,
            marker="~", text=plain))
        shown = "~" + plain[:40] + "~"
        file.issues.append(StrikethroughIssue(
            line=opener.line,
            kind="single_tilde_strikethrough",
            message=f"single-tilde strikethrough {shown!r} "
                    "is not portable (some renderers strike "
                    "it, some show a subscript, some leave "
                    "the tildes standing); use "
                    f"{'~~' + plain[:40] + '~~'!r}"))
        position += 2

    file.spans.sort(key=lambda span: (span.line, span.column,
                                      span.end_line))
    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _strikethrough_file(path: Path,
                        label: str) -> StrikethroughFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return StrikethroughFile(path=label,
                                 error=f"could not read: {exc}")
    file = check_strikethrough(text, source=label)
    file.path = label
    return file


def build_strikethrough(path: str | Path) -> StrikethroughReport:
    """Check strikethrough in the file, skill, or library at *path*.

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
        return StrikethroughReport(
            path=str(path), kind="file",
            files=[_strikethrough_file(root, root.name)])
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
    return StrikethroughReport(
        path=str(path), kind=kind,
        files=[_strikethrough_file(candidate,
                                   candidate.relative_to(root)
                                   .as_posix())
               for candidate in candidates])


def render_strikethrough(report: StrikethroughReport) -> str:
    """The report as text: one section per file, each span with
    its line range, marker, kind, and a preview of its text."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['spans']} span(s), "
             f"{summary['double']} double, "
             f"{summary['single']} single, "
             f"{summary['longer']} longer, "
             f"{summary['empty']} empty, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    flags = {"unbalanced_strikethrough": "[unbalanced]",
             "empty_strikethrough": "[empty]",
             "strikethrough_spans_blank_line":
                 "[spans blank line]",
             "spaced_strikethrough": "[spaced]",
             "single_tilde_strikethrough": "[single tilde]",
             "overlong_strikethrough_marker":
                 "[overlong marker]"}
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.spans)} span(s), "
                     f"{len(file.issues)} issue(s)")
        if not file.spans:
            lines.append("  (no strikethrough)")
        for span in file.spans:
            preview = span.text
            if len(preview) > 80:
                preview = preview[:77].rstrip() + "..."
            where = (f"line {span.line}" if span.line == span.end_line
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


def _is_source(report: StrikethroughReport,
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


def write_strikethrough(report: StrikethroughReport,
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
            else render_strikethrough(report))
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
