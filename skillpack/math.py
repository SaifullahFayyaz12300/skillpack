"""Inventory Markdown math and check delimiter health.

``emphasis`` and ``strikethrough`` look at the marked-up
words in prose, but nothing looks at the formulas — the
``$x + y$`` inline math and ``$$x^2$$`` display math a
writer drops into a skill, where one missing dollar quietly
turns the rest of the paragraph into an equation (or leaves
the dollars standing as literal text for every reader).
``math`` is that close look, over every Markdown file under
a skill folder or a library directory (or one single
Markdown file)::

    skills/alpha (skill): 2 file(s), 5 span(s), 3 inline, 2 display, 0 longer, 1 empty, 3 issue(s), 0 error(s)
    SKILL.md — 5 span(s), 3 issue(s)
      line 9 $ 'x + y' [inline]
      lines 11-13 $$ 'x^2' [display]
      line 15 $ '' [inline] [empty]
      issue line 15 [empty]: empty math '$ $' has nothing inside it; give it an expression or remove the dollars
      issue line 17 [unbalanced]: unbalanced '$$' never closes; add the closing '$$' or escape the dollars as '\\$\\$'

Spans are inline ``$...$`` (which may wrap across a line
break inside its paragraph) and display ``$$...$$`` (which
may run over many lines, blank lines included), each listed
with its line range, column, delimiter, kind, and text.
Defects are reported as issues with line numbers: a
delimiter that never pairs up (``unbalanced_math`` —
``$$x + y`` with no closing ``$$``, an inline expression
such as ``$x + y`` with no closing ``$``, or a stray closer
such as ``x + y$``), a span with nothing inside it
(``empty_math`` — ``$$$$``, ``$$ $$``, ``$ $``), an inline
span that crosses a blank line
(``math_spans_blank_line`` — renderers end the paragraph
there, so the dollars usually pair with something
unintended or not at all; display math may cross blank
lines freely), spaces just inside inline delimiters
(``spaced_math`` — ``$ x + y$``, ``$x + y $``, and
``$ x + y $`` render as literal dollars in strict
renderers; display math may be padded), and a delimiter run
longer than two dollars (``overlong_math_delimiter`` —
``$$$x$$$``, where exactly ``$$`` is the portable display
spelling; ``$$$$`` standing alone is an empty display span,
not an overlong one).

Plain currency stays clean, by a stated rule. A closing
``$`` immediately followed by a digit never closes inline
math, so ``$5 and $10``, ``$5-$10``, and ``from $5 to $10``
are amounts, not a formula. A lone amount (``$5``,
``$5.00``, ``$1,000``, ``$5k``, ``$5 million``) is currency,
and so is a digit-led dollar whose would-be span is an
amount followed by prose (``$5 and $x$`` — the first dollar
is money, the second pair is math). A tight digit-led span
is math, because currency needs no closing dollar:
``$5$``, ``$2x + 1$``, and ``$3.14$`` are formulas, and a
spaced digit-led expression (``$ 2 + 2 $``) is spaced math.
Ordinary dollars stay clean too: a variable or path mention
(``$HOME and $PATH``, ``$name and $other``, ``$HOME/bin``),
a lone ``$`` sign mentioned in prose, and an amount written
with the sign after it (``5$``) are not math, and neither is
a single ``$`` inside display math. Frontmatter, fenced
code blocks, inline code, HTML comments, link destinations
and other URLs, and backslash-escaped dollars (``\\$5``,
and ``\\$`` inside a formula) are skipped — math shown as
an example is not math. ``--strict`` turns any issue into
exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with
``autolinks``/``strikethrough``; every Markdown file under
it is scanned), or a single ``.md``/``.markdown`` file.
Math is checked per file: nothing carries across files.
Symlinks are never followed — a symlinked ``PATH``, file,
or folder is refused or skipped — and caches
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
from .strikethrough import _blank, _mask_comments_outside_code
from .validate import SKILL_FILENAME

#: Span kinds, by delimiter, as named on each span.
MATH_KINDS = ("inline", "display", "longer")

_BLANK_QUOTE_RE = re.compile(r"^ {0,3}(?:>[ \t]?)+$")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
# URL-bearing places where a dollar is part of an address,
# not prose: link/image destinations, reference definitions
# (not footnote definitions, whose text is prose), href/src/
# action/title values, autolinks, and bare URLs. Group 1,
# where present, is the part to blank; link text stays
# checked, so ``[$x$](url)`` still counts its math.
_MASK_RES = (
    re.compile(r"\b(?:href|src|action|title)\s*=\s*"
               r"(\"[^\"]*\"|'[^']*'|[^\s>]+)", re.IGNORECASE),
    re.compile(r"\]\(\s*(<[^>\n]*>|[^\s)]+)"),
    re.compile(r"(?m)^ {0,3}\[(?!\^)[^\]\n]+\]:.*$"),
    re.compile(r"<[A-Za-z][A-Za-z0-9+.-]{1,31}:[^<>\s]*>"),
    re.compile(r"<[^<>\s]+@[^<>\s]+>"),
    re.compile(r"\b(?:https?|ftp)://[^\s<>()\[\]{}|\"']+"),
    re.compile(r"\bwww\.[^\s<>()\[\]{}|\"']+"),
)
# Words that belong in a formula even written bare, so a
# spaced span holding them is still read as math.
_MATH_WORDS = frozenset(
    "alpha beta gamma delta epsilon zeta eta theta iota "
    "kappa lambda mu nu xi pi rho sigma tau upsilon phi "
    "chi psi omega sin cos tan sec csc cot arcsin arccos "
    "arctan sinh cosh tanh log ln exp lim max min sup inf "
    "det gcd lcm mod arg dim ker span rank trace diag adj "
    "hom ext proj spec".split())
# Connector words that mark ordinary prose between dollars.
_PROSE_WORDS = frozenset(
    "and the for with from then than that this into over "
    "per via are was were has have had not but all any "
    "each when where which while".split())
# A dollar followed by one of these is sentence punctuation
# or a closing bracket, never the start of a formula.
_NOT_OPEN_AFTER = ".,;:!?%)]}"
_AMOUNT_RE = re.compile(
    r"^\d[\d,]*(?:\.\d+)?[kKmMbB%]?(?=$|[\s.,;:!?)\]])")


def _kind(dollars: int) -> str:
    return {1: "inline", 2: "display"}.get(dollars, "longer")


def _shown(dollars: int) -> str:
    """A delimiter run as shown in a message, capped."""
    if dollars > 10:
        return "$" * 10 + "…"
    return "$" * dollars


@dataclass
class MathIssue:
    """One defect in the math: what, and where."""

    line: int  # 1-based
    kind: str  # unbalanced_math | empty_math
    #            | math_spans_blank_line | spaced_math
    #            | overlong_math_delimiter
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class MathSpan:
    """One Markdown math span in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based line of the opening delimiter
    end_line: int  # 1-based line of the closing delimiter
    column: int  # 1-based column of the opening delimiter
    delimiter: str  # "$", "$$", or a longer run of dollars
    text: str  # inner expression, whitespace collapsed

    @property
    def kind(self) -> str:
        return _kind(len(self.delimiter))

    @property
    def empty(self) -> bool:
        return not self.text

    @property
    def chars(self) -> int:
        return len(self.text)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "end_line": self.end_line,
            "column": self.column,
            "delimiter": self.delimiter,
            "kind": self.kind,
            "text": self.text,
            "chars": self.chars,
            "empty": self.empty,
        }


@dataclass
class MathFile:
    """One Markdown file's math spans and issues."""

    path: str  # root-relative POSIX path; the file name for one file
    spans: list[MathSpan] = field(default_factory=list)
    issues: list[MathIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "spans": [span.to_dict() for span in self.spans],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class MathReport:
    """Math of one file, one skill, or a library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[MathFile] = field(default_factory=list)

    @property
    def spans(self) -> list[MathSpan]:
        return [span for file in self.files for span in file.spans]

    @property
    def issues(self) -> list[MathIssue]:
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
            "inline": sum(1 for span in spans
                          if span.kind == "inline"),
            "display": sum(1 for span in spans
                           if span.kind == "display"),
            "longer": sum(1 for span in spans
                          if span.kind == "longer"),
            "empty": sum(1 for issue in self.issues
                         if issue.kind == "empty_math"),
            "unbalanced": sum(
                1 for issue in self.issues
                if issue.kind == "unbalanced_math"),
            "blank_line_spans": sum(
                1 for issue in self.issues
                if issue.kind == "math_spans_blank_line"),
            "spaced": sum(
                1 for issue in self.issues
                if issue.kind == "spaced_math"),
            "overlong": sum(
                1 for issue in self.issues
                if issue.kind == "overlong_math_delimiter"),
            "files_without_math": sum(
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
    """One run of dollars while scanning a file."""

    start: int  # offset in the joined masked text
    end: int  # offset just past the run
    line: int  # 1-based
    column: int  # 1-based
    before: str  # neighbouring character, "" at the edge
    after: str

    @property
    def length(self) -> int:
        return self.end - self.start


def _mask_non_prose(text: str) -> str:
    """Blank code spans and URL-bearing places in *text*.

    Comments are already blanked by the caller (a comment
    shown as inline code is text, so comments go first, with
    code spans protected). What remains is prose, where math
    counts — except inside a URL, where a dollar is part of
    the address.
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
    """Inner expression: comments dropped, space collapsed.

    Blockquote markers at line starts go too, so display
    math quoted over several lines reads as one expression.
    """
    text = _COMMENT_RE.sub("", raw)
    text = re.sub(r"(?m)^[ \t]*(?:>[ \t]?)+", "", text)
    return " ".join(text.split())


def _prose_like(content: str) -> bool:
    """True when *content* reads as prose, not a formula.

    Used only where the dollars are ambiguous — a spaced or
    blank-line-crossing inline span, or an unpaired dollar.
    ``\\text{...}`` and ``\\commands`` are removed first, so
    ``\\text{hello world}`` and ``\\sin x`` stay math. Two
    plain words in a row, a connector word, a sentence
    break, or an amount followed by a word (``5 and``) mark
    prose; single-letter variables and bare math words
    (``alpha + beta``) do not.
    """
    text = re.sub(
        r"\\(?:text|mathrm|operatorname|textbf|textit|"
        r"textsf|texttt)\s*\{[^{}]*\}", " ", content)
    text = re.sub(r"\\[A-Za-z]+", " ", text)
    if re.search(r"[.!?]\s+[A-Z][a-z]", text):
        return True
    if re.match(r"\s*\d[\d,.]*\s+[A-Za-z]{2,}\b", text):
        return True
    words = re.findall(r"[A-Za-z]+", text)
    for first, second in zip(words, words[1:]):
        if first.lower() in _MATH_WORDS \
                or second.lower() in _MATH_WORDS:
            continue
        if len(first) >= 2 and len(second) >= 2:
            return True
        if first.lower() in _PROSE_WORDS \
                or second.lower() in _PROSE_WORDS:
            return True
    return False


def _literal_like(segment: str) -> bool:
    """True when a dollar starts a variable, path, or amount.

    ``$HOME``, ``$HOME/bin``, ``${HOME}``, ``$my_var``, and
    ``$5`` followed by prose or punctuation are mentions,
    not formulas. A name with an operator after it
    (``$HOME + PATH``) is not literal here: the operator is
    judged by :func:`_expression_like` instead.
    """
    text = segment.lstrip()
    if _AMOUNT_RE.match(text):
        rest = text[_AMOUNT_RE.match(text).end():]
        return not re.match(r"\s*[-+*/=<>^_]", rest) \
            or bool(re.match(r"\s*[-+*/]\s*[A-Za-z]{2,}\b",
                             rest)) and _prose_like(segment)
    match = re.match(
        r"(?:\{[A-Za-z_][A-Za-z0-9_]*\}"
        r"|[A-Za-z_][A-Za-z0-9_]*(?:/[A-Za-z0-9_.-]+)*)",
        text)
    if not match:
        return False
    name = match.group(0)
    rest = text[match.end():]
    if rest and not re.match(r"(?:\s+[A-Za-z]|\s*$|"
                             r"[.,;:!?)\]])", rest):
        return False
    # A path, a braced name, an all-caps name, or a name
    # with a word-like underscore part is a mention. A lone
    # letter or ``x_i`` is a formula variable instead.
    if name.startswith("{") or "/" in name:
        return True
    if len(name) >= 2 and name.upper() == name:
        return True
    if "_" in name and all(len(part) >= 2
                           for part in name.split("_") if part):
        return True
    if not rest and re.match(r"[A-Za-z]{2}[A-Za-z0-9]*$",
                             name) \
            and name.lower() not in _MATH_WORDS:
        return True
    return bool(re.match(r"\s+[A-Za-z]", rest)) \
        and not _expression_like(segment)


def _expression_like(segment: str) -> bool:
    """True when text after a dollar reads as a formula.

    A ``\\command``, a relation or script (``=``, ``<``,
    ``x_i``, ``x^2``), an operator between two terms
    (``x + y``, ``2 * x``), a function call (``f(x)``), or a
    leading sign or bracket with an operator after it. A
    plain word, a name followed by prose, and an amount
    followed by prose are not expressions.
    """
    text = segment.strip()
    if not text:
        return False
    if re.search(r"\\[A-Za-z]", text):
        return True
    if re.search(r"[=<>]", text):
        return True
    if re.search(r"[A-Za-z0-9)\]}][_^][A-Za-z0-9({\\]", text):
        return True
    if re.search(r"[A-Za-z0-9)\]}]\s*[-+*/]\s*"
                 r"[A-Za-z0-9(\\{\[]", text):
        return True
    if re.search(r"[A-Za-z0-9)\]}]\s*[-+*/=<>]\s*$", text):
        return True
    if re.match(r"[-+|]\s*[A-Za-z0-9(\\]", text):
        return True
    if re.match(r"[A-Za-z]\([^)]*\)\s*$", text):
        return True
    if re.match(r"[\[({][^\])}]*[\])}]\s*[-+*/=<>]", text):
        return True
    if re.match(r"\d+[a-z]\b", text) \
            and not _AMOUNT_RE.match(text):
        return True
    return False


def check_math(text: str, *, source: str = "") -> MathFile:
    """The math in one Markdown document, spans checked.

    Each span is tagged with *source*. Unbalanced
    delimiters, empty spans, inline spans crossing a blank
    line, spaces just inside inline delimiters, and
    overlong delimiter runs are issues. Frontmatter, fenced
    code, inline code, HTML comments, URLs, and escaped
    dollars are skipped, and plain currency amounts and
    variable mentions are literal, by the rule in the
    module docstring.
    """
    lines = text.splitlines()
    visible = _visible_lines(lines)
    file = MathFile(path=source)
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

    # Every unescaped dollar run in the prose.
    runs: list[_Run] = []
    index = 0
    while index < len(joined):
        if joined[index] != "$" or _escaped(joined, index):
            index += 1
            continue
        end = index
        while end < len(joined) and joined[end] == "$":
            end += 1
        line = line_of(index)
        runs.append(_Run(
            start=index, end=end, line=line,
            column=index - line_starts[line - 1] + 1,
            before=joined[index - 1] if index else "",
            after=joined[end] if end < len(joined) else ""))
        index = end

    def add_span(opener: _Run, closer: _Run,
                 dollars: int) -> str:
        """Record one paired span; return its plain text."""
        raw = joined_base[opener.end:closer.start]
        plain = _plain_inner(raw)
        file.spans.append(MathSpan(
            source=source, line=opener.line,
            end_line=closer.line, column=opener.column,
            delimiter="$" * dollars, text=plain))
        if not plain:
            shown = "$" * dollars + " " + "$" * dollars
            if opener is closer:
                shown = "$" * dollars
            file.issues.append(MathIssue(
                line=opener.line, kind="empty_math",
                message=f"empty math {shown!r} has nothing "
                        "inside it; give it an expression or "
                        "remove the dollars"))
        return plain

    def report_overlong(run: _Run) -> None:
        file.issues.append(MathIssue(
            line=run.line, kind="overlong_math_delimiter",
            message=f"math delimiter {_shown(run.length)!r} "
                    "is longer than '$$'; use exactly '$$' "
                    "for display math (or '$' inline)"))

    def report_unpaired(run: _Run, segment: str) -> None:
        """Judge a single dollar that paired with nothing.

        Currency, a variable mention, and a lone dollar sign
        in prose stay clean; an expression with no closing
        dollar and a stray closer after an expression are
        unbalanced.
        """
        # Only this paragraph speaks for the opener: words
        # after a blank line belong to another block.
        paragraph = re.split(r"\n[ \t]*(?:>[ \t]?)*\n",
                             segment, maxsplit=1)[0]
        if not run.after or run.after.isspace() \
                or run.after in _NOT_OPEN_AFTER:
            # A stray closer hugs the expression before it
            # (``x + y$``); ``5$`` is an amount and a dollar
            # after a space is the sign itself, mentioned.
            if run.before and not run.before.isdigit() \
                    and (run.before.isalnum()
                         or run.before in "})]"):
                file.issues.append(MathIssue(
                    line=run.line, kind="unbalanced_math",
                    message="unbalanced '$' closes nothing; "
                            "add the opening '$' or escape "
                            "it as '\\$'"))
            return
        if _literal_like(paragraph):
            return
        if paragraph.lstrip()[:1].isdigit() \
                and _prose_like(paragraph):
            return  # an amount followed by prose: currency
        if re.match(r"\s*\d[\d,.]*\s*[-+*/]\s*$", paragraph):
            return  # ``$5 - $10``: a range of amounts
        if _expression_like(paragraph):
            file.issues.append(MathIssue(
                line=run.line, kind="unbalanced_math",
                message="unbalanced '$' never closes; add "
                        "the closing '$' or escape it as "
                        "'\\$'"))

    position = 0
    while position < len(runs):
        run = runs[position]
        if run.length >= 4 and not run.before.isalnum() \
                and not run.after.isalnum():
            # ``$$$$`` standing alone is an empty display
            # span (opener and closer together), not an
            # opener waiting for a closer. A longer run is
            # empty and overlong as well.
            add_span(run, run, run.length)
            if run.length > 4:
                report_overlong(run)
            position += 1
            continue
        if run.length >= 2:
            # Display math: the next run of two or more
            # dollars closes it; single dollars inside are
            # part of the expression.
            closer_at = next(
                (later for later in range(position + 1,
                                          len(runs))
                 if runs[later].length >= 2),
                None)
            if closer_at is None:
                file.issues.append(MathIssue(
                    line=run.line, kind="unbalanced_math",
                    message=f"unbalanced "
                            f"{_shown(run.length)!r} never "
                            "closes; add the closing '$$' "
                            "or escape the dollars as "
                            "'\\$\\$'"))
                if run.length > 2:
                    report_overlong(run)
                position += 1
                continue
            closer = runs[closer_at]
            add_span(run, closer,
                     max(run.length, closer.length))
            if run.length > 2:
                report_overlong(run)
            if closer.length > 2:
                report_overlong(closer)
            position = closer_at + 1
            continue
        # Inline math: only the very next dollar run can
        # close it. A display run in between means this
        # dollar never closed, and a closing dollar
        # immediately followed by a digit is the next
        # currency amount, never a closer.
        following = runs[position + 1] \
            if position + 1 < len(runs) else None
        if following is None:
            report_unpaired(run, joined[run.end:])
            position += 1
            continue
        content = joined[run.end:following.start]
        if following.length >= 2 \
                or following.after.isdigit():
            report_unpaired(run, content)
            position += 1
            continue
        raw = joined_base[run.end:following.start]
        plain = _plain_inner(raw)
        crosses_blank = any(run.line < brk < following.line
                            for brk in breaks)
        # A space or tab against the expression, not the
        # newline of a wrapped or blank-line-crossing span.
        spaced = raw[:1] in (" ", "\t") \
            or raw[-1:] in (" ", "\t")
        # A dollar followed by sentence punctuation, or a
        # span holding only punctuation, is not a formula.
        eligible = run.after not in _NOT_OPEN_AFTER \
            and not (plain and all(
                char in ".,;:!?" for char in plain))
        if eligible and not plain and crosses_blank \
                and following.after \
                and not following.after.isspace() \
                and following.after not in _NOT_OPEN_AFTER:
            # ``$`` … blank line … ``$x$``: the second
            # dollar opens the formula after the break; it
            # does not close an empty span before it.
            eligible = False
        if eligible and plain and crosses_blank and (
                _prose_like(content)
                or _literal_like(content.strip())
                and not _expression_like(content)):
            # Two amounts, variables, or prose paragraphs
            # with a dollar in each are not one formula.
            eligible = False
        if eligible and plain and spaced and not crosses_blank \
                and _prose_like(content):
            # ``$5 and $x$`` and ``$name and $other``: the
            # first dollar is money or a variable, and the
            # spaced would-be closing dollar opens what
            # follows instead.
            eligible = False
        if eligible and plain and not crosses_blank \
                and raw[-1:].isspace() \
                and re.match(r"(?:\{[A-Za-z_][A-Za-z0-9_]*\}"
                             r"|\([A-Za-z_][A-Za-z0-9_]*\)"
                             r"|[A-Za-z_][A-Za-z0-9_]*"
                             r"|\d[\d,.]*)[.,;:!?]?$", plain) \
                and (following.after.isalnum()
                     or following.after in ("\\", "(", "[",
                                            "{")):
            # ``$PATH, $name``: a lone name or amount, a
            # space, then a dollar tight against the next
            # word is two mentions, not spaced math. A
            # spaced closer followed by a space or the end
            # of the line (``$alpha $``) still pairs.
            eligible = False
        if eligible and re.match(
                r"[A-Z_][A-Z0-9_]{1,}[/.:-]$", content) \
                and (following.after.isalnum()
                     or following.after == "_"):
            # ``$HOME/$PATH`` is two paths, not a quotient.
            eligible = False
        if not eligible:
            report_unpaired(run, content)
            position += 1
            continue
        add_span(run, following, 1)
        if plain and spaced:
            shown = "$" + plain[:40] + "$"
            file.issues.append(MathIssue(
                line=run.line, kind="spaced_math",
                message=f"inline math '$' opened on line "
                        f"{run.line} has a space just inside "
                        "its delimiters, so strict renderers "
                        "leave the dollars standing; hug the "
                        f"expression, as in {shown!r}"))
        if crosses_blank:
            file.issues.append(MathIssue(
                line=run.line, kind="math_spans_blank_line",
                message=f"inline math '$' opened on line "
                        f"{run.line} spans a blank line "
                        f"before closing on line "
                        f"{following.line}; close it inside "
                        "its paragraph or use '$$...$$' "
                        "display math"))
        position += 2

    file.spans.sort(key=lambda span: (span.line, span.column,
                                      span.end_line))
    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _math_file(path: Path, label: str) -> MathFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return MathFile(path=label,
                        error=f"could not read: {exc}")
    file = check_math(text, source=label)
    file.path = label
    return file


def build_math(path: str | Path) -> MathReport:
    """Check math in the file, skill, or library at *path*.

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
        return MathReport(
            path=str(path), kind="file",
            files=[_math_file(root, root.name)])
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
    return MathReport(
        path=str(path), kind=kind,
        files=[_math_file(candidate,
                          candidate.relative_to(root).as_posix())
               for candidate in candidates])


def render_math(report: MathReport) -> str:
    """The report as text: one section per file, each span with
    its line range, delimiter, kind, and a preview of its text."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['spans']} span(s), "
             f"{summary['inline']} inline, "
             f"{summary['display']} display, "
             f"{summary['longer']} longer, "
             f"{summary['empty']} empty, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    flags = {"unbalanced_math": "[unbalanced]",
             "empty_math": "[empty]",
             "math_spans_blank_line": "[spans blank line]",
             "spaced_math": "[spaced]",
             "overlong_math_delimiter": "[overlong marker]"}
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.spans)} span(s), "
                     f"{len(file.issues)} issue(s)")
        if not file.spans:
            lines.append("  (no math)")
        for span in file.spans:
            preview = span.text
            if len(preview) > 80:
                preview = preview[:77].rstrip() + "..."
            where = (f"line {span.line}"
                     if span.line == span.end_line
                     else f"lines {span.line}-{span.end_line}")
            line = (f"  {where} {span.delimiter} {preview!r} "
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


def _is_source(report: MathReport, destination: Path) -> bool:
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


def write_math(report: MathReport, output: str | Path, *,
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
            if as_json else render_math(report))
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
