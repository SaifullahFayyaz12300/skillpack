"""Inventory Markdown subscripts and check span health.

``superscripts`` looks at the raised words in prose, but
nothing looks at the lowered ones — the ``H~2~O`` or
``CO~2~`` a writer dropped below the line, where one
missing tilde leaves the marker standing as literal text
(or pairs with some later ``~`` and lowers half the
paragraph). ``subscripts`` is that close look, over every
Markdown file under a skill folder or a library directory
(or one single Markdown file)::

    skills/alpha (skill): 2 file(s), 3 span(s), 2 single, 1 longer, 1 empty, 3 issue(s), 0 error(s)
    SKILL.md — 3 span(s), 3 issue(s)
      line 9 ~ '2' [single]
      line 11 ~~~ '' [longer] [empty]
      issue line 11 [empty]: empty subscript '~~~' has nothing inside it; give it text or remove the markers
      issue line 13 [unbalanced]: unbalanced '~' never closes; add the closing '~' or escape it

Spans are ``~text~`` with a single tilde each side, each
listed with its line range, column, marker, kind, and
text. Nesting works as renderers treat it:
``~outer ~inner~ outer~`` is two spans, lowered text may
sit inside a word (``H~2~O``, ``un~marked~done``) or wrap
across a line break inside its paragraph. Defects are
reported as issues with line numbers: a marker that never
pairs up (``unbalanced_subscript`` — ``H~2`` with no
close, or a stray closer such as ``2~ done``), a span with
nothing inside it (``empty_subscript`` — ``~ ~``, or a
``~~~`` standing alone), a span that crosses a blank line
(``subscript_spans_blank_line`` — renderers end the
paragraph there, so the markers usually pair with
something unintended or not at all), markers with a space
against the text (``spaced_subscript`` — ``~ 2~``, ``~2 ~``,
and ``~ 2 ~`` render as literal tildes in strict
renderers), and a marker run longer than one tilde
(``overlong_subscript_marker`` — ``~~~2~~~``, where
exactly ``~`` is the portable spelling).

The double tilde is not subscript territory at all:
exactly ``~~`` is strikethrough, paired (``~~old way~~``)
or lone, and is never counted here — ``strikethrough``
checks that text, and an empty ``~~~~`` is its empty span,
not this command's. A run of three or more tildes is
claimed here as an overlong subscript marker (paired, or
standing alone as an empty span); ``strikethrough`` reads
the same run its own way, so both commands may flag it.
Ordinary single tildes stay clean too, by stated rules: an
unpaired approximation at a word boundary (``~5``,
``about ~50%``, ``~ 5``, and two of them on one line as in
``~5 to ~10`` or ``~ 5 to ~ 10``), a range (``5~10``), a
home path (``~/bin``, ``~user``, ``~user/bin``), and a lone
spaced tilde (``a ~ b``) are not subscripts missing a
close — while a spaced pair around one token (``~ 2 ~``)
is still a spaced subscript, because approximations need
no closing marker. Frontmatter, fenced code blocks
(``~~~`` fences included), inline code (including code
inside a subscript span, which stays part of the span's
text), HTML comments and tags, link destinations and
other URLs, and backslash-escaped tildes (``\\~not
lowered\\~``) are skipped — a subscript shown as an
example is not a subscript. ``--strict`` turns any issue
into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with
``superscripts``/``highlights``; every Markdown file under
it is scanned), or a single ``.md``/``.markdown`` file.
Subscripts are checked per file: nothing carries across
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
SUBSCRIPT_KINDS = ("single", "longer")

_BLANK_QUOTE_RE = re.compile(r"^ {0,3}(?:>[ \t]?)+$")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")
# Places where a tilde is not prose subscript markup:
# HTML tags (attributes included) and URL-bearing places
# (link/image destinations, reference-definition
# destinations, href/src/action/title values, autolinks,
# bare URLs), where a tilde is part of an address such as
# ``~user``. Group 1, where present, is the part to blank;
# link text and reference titles stay checked, so
# ``[H~2~O](url)`` still counts its subscript, and a
# footnote definition's text is prose, so only a plain
# reference destination is blanked, never ``[^1]:`` text.
_MASK_RES = (
    re.compile(r"</?[A-Za-z][^>\n]*>"),
    re.compile(r"\b(?:href|src|action|title)[ \t]*=[ \t]*"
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
# or a closer: "~ 2~" after a bracket, "~2 ~." before
# sentence punctuation.
_OPEN_BEFORE = "([{\"'<*_`>|-"
_CLOSE_AFTER = ")]}.,;:!?\"'>|*_`"


def _kind(tildes: int) -> str:
    return "single" if tildes == 1 else "longer"


def _shown(tildes: int) -> str:
    """A marker run as shown in a message, capped when huge."""
    if tildes > 10:
        return "~" * 10 + "…"
    return "~" * tildes


@dataclass
class SubscriptIssue:
    """One defect in the subscripts: what, and where."""

    line: int  # 1-based
    kind: str  # unbalanced_subscript | empty_subscript
    #            | subscript_spans_blank_line
    #            | spaced_subscript
    #            | overlong_subscript_marker
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class SubscriptSpan:
    """One Markdown subscript span in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based line of the opening marker
    end_line: int  # 1-based line of the closing marker
    column: int  # 1-based column of the opening marker
    marker: str  # "~", or a longer run of tildes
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
class SubscriptsFile:
    """One Markdown file's subscript spans and issues."""

    path: str  # root-relative POSIX path; the file name for one file
    spans: list[SubscriptSpan] = field(default_factory=list)
    issues: list[SubscriptIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "spans": [span.to_dict() for span in self.spans],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class SubscriptsReport:
    """Subscripts of one file, one skill, or a library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[SubscriptsFile] = field(default_factory=list)

    @property
    def spans(self) -> list[SubscriptSpan]:
        return [span for file in self.files for span in file.spans]

    @property
    def issues(self) -> list[SubscriptIssue]:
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
            "longer": sum(1 for span in spans
                          if span.kind == "longer"),
            "empty": sum(1 for issue in self.issues
                         if issue.kind == "empty_subscript"),
            "unbalanced": sum(
                1 for issue in self.issues
                if issue.kind == "unbalanced_subscript"),
            "blank_line_spans": sum(
                1 for issue in self.issues
                if issue.kind == "subscript_spans_blank_line"),
            "spaced": sum(
                1 for issue in self.issues
                if issue.kind == "spaced_subscript"),
            "overlong": sum(
                1 for issue in self.issues
                if issue.kind == "overlong_subscript_marker"),
            "files_without_subscripts": sum(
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
    can_open: bool = False
    can_close: bool = False
    paired: bool = False
    overlong_reported: bool = False

    @property
    def length(self) -> int:
        return self.end - self.start


def _mask_non_prose(text: str) -> str:
    """Blank code spans and non-prose places in *text*.

    Comments are already blanked by the caller (a comment
    shown as inline code is text, so comments go first, with
    code spans protected). What remains is prose, where
    subscripts count — except inside an HTML tag or a
    URL, where a tilde is not markup.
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
    HTML comments and tags go entirely. Nested subscript
    markers go too; an escaped tilde or space is text.
    """
    text = _COMMENT_RE.sub("", raw)
    text = re.sub(r"(?m)^[ \t]*(?:>[ \t]?)+", "", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = _TAG_RE.sub("", text)
    # Escaped tildes and ranges are text, not markers, so
    # they are sheltered before nested markup is dropped.
    text = text.replace("\\~", "\x00").replace("\\ ", " ")
    text = re.sub(r"(\d)\~(\d)",
                  lambda m: m.group(1) + "\x00" + m.group(2), text)
    text = re.sub(r"[*_~`^]+", "", text)
    return " ".join(text.split()).replace("\x00", "~")


def check_subscripts(text: str, *,
                       source: str = "") -> SubscriptsFile:
    """The subscripts in one Markdown document, spans checked.

    Each span is tagged with *source*. Unbalanced markers,
    empty spans, spans crossing a blank line, spaced
    markers, and overlong marker runs are issues.
    Frontmatter, fenced code, inline code, HTML comments
    and tags, URLs, and escaped tildes are skipped, and
    strikethrough (``~~``), an unpaired approximation or
    ``~user`` path, a spaced tilde, and a tilde between
    two digits are literal.
    """
    lines = text.splitlines()
    visible = _visible_lines(lines)
    file = SubscriptsFile(path=source)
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

    # Every unescaped run of tildes in the prose that can
    # be subscript markup. Exactly ``~~`` is strikethrough
    # territory, paired or lone, so it is never collected;
    # a tilde between two digits is a range (5~10), never a
    # marker; and ``~/`` starts a home path. None of those
    # is even collected; non-prose tildes were masked above.
    runs: list[_Run] = []
    index = 0
    while index < len(joined):
        if joined[index] != "~" or _escaped(joined, index):
            index += 1
            continue
        end = index
        while end < len(joined) and joined[end] == "~":
            end += 1
        before = joined[index - 1] if index else ""
        after = joined[end] if end < len(joined) else ""
        if end - index != 2 and after != "/" and not (
                end - index == 1 and before.isdigit()
                and after.isdigit()):
            line = line_of(index)
            runs.append(_Run(
                start=index, end=end, line=line,
                column=index - line_starts[line - 1] + 1,
                before=before, after=after))
        index = end

    def add_span(opener: _Run, closer: _Run) -> None:
        raw = joined_base[opener.end:closer.start]
        plain = _plain_inner(raw)
        marker = "~" * max(opener.length, closer.length)
        file.spans.append(SubscriptSpan(
            source=source, line=opener.line,
            end_line=closer.line, column=opener.column,
            marker=marker, text=plain))
        if not plain:
            shown = marker + raw + marker
            if len(shown) > 24:
                shown = marker + "…" + marker
            file.issues.append(SubscriptIssue(
                line=opener.line, kind="empty_subscript",
                message=f"empty subscript {shown!r} has "
                        "nothing inside it; give it text or "
                        "remove the markers"))
        elif raw[:1].isspace() or raw[-1:].isspace():
            file.issues.append(SubscriptIssue(
                line=opener.line, kind="spaced_subscript",
                message=f"subscript {marker!r} opened on "
                        f"line {opener.line} has a space "
                        "against its text, so strict renderers "
                        "leave the tildes standing; hug "
                        "the text, as in "
                        f"{marker + plain[:40] + marker!r}"))
        if any(opener.line < brk < closer.line
               for brk in breaks):
            file.issues.append(SubscriptIssue(
                line=opener.line,
                kind="subscript_spans_blank_line",
                message=f"subscript {marker!r} opened on "
                        f"line {opener.line} spans a blank "
                        "line before closing on line "
                        f"{closer.line}; close it inside its "
                        "paragraph or repeat the markers"))

    def report_overlong(run: _Run) -> None:
        if run.length > 1 and not run.overlong_reported:
            run.overlong_reported = True
            file.issues.append(SubscriptIssue(
                line=run.line,
                kind="overlong_subscript_marker",
                message=f"subscript marker "
                        f"{_shown(run.length)!r} is longer "
                        "than '~'; use exactly '~' on each "
                        "side"))

    def spaced_only(run: _Run) -> bool:
        """True when *run* hugs no text on either side.

        Such a marker can still pair as a spaced subscript,
        but left unpaired it is ordinary prose (``a ~ b``,
        ``~ 5`` about five, a lone ``~``), which needs no
        closing marker.
        """
        return (not run.before or run.before.isspace()) \
            and (not run.after or run.after.isspace())

    def at_boundary(run: _Run) -> bool:
        """True when *run* starts a word rather than hugging
        the end of one: start of text, after space, or after
        opening punctuation, as in ``(~5)``."""
        return not run.before or run.before.isspace() \
            or run.before in _OPEN_BEFORE

    def literal(run: _Run) -> bool:
        """True when an unpaired single tilde is ordinary.

        At a word boundary, ``~5`` (or ``~.5``, ``~-5``,
        ``~$5``) is an approximation and ``~user`` a home
        path, so neither is a subscript missing its close.
        A tilde hugging the end of a word (``H~2``, ``2~``)
        is subscript-shaped and stays an issue unpaired.
        """
        if run.length != 1 or not at_boundary(run):
            return False
        if run.after.isdigit() or run.after.isalpha() \
                or run.after == "_":
            return True
        following = joined[run.end + 1:run.end + 2]
        return run.after in ".+-$" and following.isdigit()

    def approx_shaped(run: _Run) -> bool:
        """True when *run* reads as an approximation opener:
        at a word boundary, heading for a number (``~5``,
        ``~ 5``), so a later spaced tilde is a second
        approximation, not its closing marker."""
        if run.length != 1 or not at_boundary(run):
            return False
        rest = joined[run.end:run.end + 8].lstrip()
        return bool(rest) and (rest[0].isdigit() or (
            rest[0] in ".+-$" and len(rest) > 1
            and rest[1].isdigit()))

    def literal_shaped(run: _Run) -> bool:
        """True when *run* reads as ordinary prose at a word
        boundary: an approximation (``~5``) or a home path
        (``~user``), not a subscript marker."""
        return approx_shaped(run) or (
            run.length == 1 and at_boundary(run)
            and (run.after.isalpha() or run.after == "_"))

    for run in runs:
        tight_open = bool(run.after) \
            and not run.after.isspace()
        tight_close = bool(run.before) \
            and not run.before.isspace()
        # Only exactly "~" may be spaced: a run of three
        # or more is overlong, never spaced markup, and
        # "~~" was not collected at all.
        spaced_open = run.length == 1 and bool(run.after) \
            and run.after.isspace() and (
                not run.before or run.before.isspace()
                or run.before in _OPEN_BEFORE)
        spaced_close = run.length == 1 and bool(run.before) \
            and run.before.isspace() and (
                not run.after or run.after.isspace()
                or run.after in _CLOSE_AFTER)
        run.can_open = tight_open or spaced_open
        run.can_close = tight_close or spaced_close

    stack: list[_Run] = []
    for run in runs:
        # A spaced pair counts only on one line: spaced
        # tildes on different lines (``a ~ b`` ... a lone
        # ``~`` below) are two literal tildes, not one
        # spaced subscript.
        spaced_pair = stack and stack[-1].after.isspace() \
            and run.before.isspace() \
            and stack[-1].line != run.line \
            and joined_base[stack[-1].end:run.start].strip()
        # Two ordinary tildes are not one subscript
        # (``~5 to ~10``, ``~ 5 to ~ 10``, ``(~5)`` beside
        # ``(~10)``, ``~user, a ~ b``): a literal-shaped
        # tilde never closes a literal-shaped opener, and a
        # spaced tilde after a phrase (``~5 to ~ done``)
        # does not close one either. A spaced pair around
        # a single token (``~ 2 ~``) still counts.
        approx_pair = stack and literal_shaped(stack[-1]) \
            and (literal_shaped(run) or (
                run.before.isspace()
                and len(joined_base[stack[-1].end:run.start]
                        .split()) > 1))
        if run.can_close and stack and not spaced_pair \
                and not approx_pair:
            opener = stack.pop()
            opener.paired = run.paired = True
            report_overlong(opener)
            report_overlong(run)
            add_span(opener, run)
            continue
        if run.can_open:
            stack.append(run)
            continue
        if run.length >= 2:
            # A run of three or more tildes standing alone
            # between spaces or punctuation is an empty,
            # overlong span ('~~~'), not an opener waiting
            # for a closer. Exactly two never reaches here:
            # ``~~`` is strikethrough, not subscript.
            marker = _shown(run.length)
            file.spans.append(SubscriptSpan(
                source=source, line=run.line, end_line=run.line,
                column=run.column, marker="~" * run.length,
                text=""))
            file.issues.append(SubscriptIssue(
                line=run.line, kind="empty_subscript",
                message=f"empty subscript {marker!r} has "
                        "nothing inside it; give it text or "
                        "remove the markers"))
            report_overlong(run)
        elif run.can_close and not spaced_only(run) \
                and not literal(run):
            file.issues.append(SubscriptIssue(
                line=run.line,
                kind="unbalanced_subscript",
                message=f"unbalanced "
                        f"{_shown(run.length)!r} closes "
                        "nothing; add the opening '~' or "
                        "escape it"))
            report_overlong(run)
    for opener in stack:
        if not spaced_only(opener) and not literal(opener):
            file.issues.append(SubscriptIssue(
                line=opener.line,
                kind="unbalanced_subscript",
                message=f"unbalanced "
                        f"{_shown(opener.length)!r} never "
                        "closes; add the closing '~' or "
                        "escape it"))
            report_overlong(opener)

    file.spans.sort(key=lambda span: (span.line, span.column,
                                      span.end_line))
    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _subscripts_file(path: Path, label: str) -> SubscriptsFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return SubscriptsFile(path=label,
                              error=f"could not read: {exc}")
    file = check_subscripts(text, source=label)
    file.path = label
    return file


def build_subscripts(path: str | Path) -> SubscriptsReport:
    """Check subscripts in the file, skill, or library at *path*.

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
        return SubscriptsReport(
            path=str(path), kind="file",
            files=[_subscripts_file(root, root.name)])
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
    return SubscriptsReport(
        path=str(path), kind=kind,
        files=[_subscripts_file(candidate,
                                candidate.relative_to(root)
                                .as_posix())
               for candidate in candidates])


def render_subscripts(report: SubscriptsReport) -> str:
    """The report as text: one section per file, each span with
    its line range, marker, kind, and a preview of its text."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['spans']} span(s), "
             f"{summary['single']} single, "
             f"{summary['longer']} longer, "
             f"{summary['empty']} empty, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    flags = {"unbalanced_subscript": "[unbalanced]",
             "empty_subscript": "[empty]",
             "subscript_spans_blank_line":
                 "[spans blank line]",
             "spaced_subscript": "[spaced]",
             "overlong_subscript_marker":
                 "[overlong marker]"}
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.spans)} span(s), "
                     f"{len(file.issues)} issue(s)")
        if not file.spans:
            lines.append("  (no subscripts)")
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


def _is_source(report: SubscriptsReport,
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


def write_subscripts(report: SubscriptsReport,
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
            if as_json else render_subscripts(report))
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
