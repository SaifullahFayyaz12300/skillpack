"""Inventory Markdown ``<kbd>`` keyboard keys and check span health.

Shortcuts in prose are written with the HTML keyboard
element — ``<kbd>Ctrl</kbd>+<kbd>C</kbd>`` — but nothing
checks those tags: one missing ``</kbd>`` leaves the rest
of the paragraph styled as a key, an empty pair renders
as a stray key cap, and a whole sentence wrapped as one
"key" helps nobody. ``kbd`` is that close look, over every
Markdown file under a skill folder or a library directory
(or one single Markdown file)::

    skills/alpha (skill): 2 file(s), 3 span(s), 2 plain, 1 attributed, 1 empty, 3 issue(s), 0 error(s)
    SKILL.md — 3 span(s), 3 issue(s)
      line 9 <kbd> 'Ctrl' [plain]
      line 11 <kbd class="key"> '' [attributed] [empty]
      issue line 11 [empty]: empty kbd span '<kbd class="key"></kbd>' has nothing inside it; give it the key name or remove the tags
      issue line 13 [unbalanced]: unbalanced '<kbd>' never closes; add the closing '</kbd>' or remove the tag

Each span is listed with its line range, column, opening
tag as written, kind (``plain`` for a bare ``<kbd>``,
``attributed`` when the opening tag carries attributes),
attributes, and text. Tag names are case-insensitive, as
in HTML, so ``<KBD>`` and ``<Kbd>`` count and are never
flagged for their case. Attributes are allowed by stated
rule — ``<kbd class="key">`` is fine and recorded — but
they must be well-formed (``name``, ``name=value``,
``name="value"``, or ``name='value'``); anything else is
a ``malformed_kbd`` issue, as are a self-closing
``<kbd/>`` (``kbd`` is not a void element), a spaced tag
such as ``< kbd>`` or ``</ kbd>`` (renderers leave those
standing as literal text), attributes on a closing tag,
and a tag that never ends with ``>``. Defects are
reported as issues with line numbers: an opening tag that
never closes or a closing tag that closes nothing
(``unbalanced_kbd``), a span with nothing inside it
(``empty_kbd`` — ``<kbd></kbd>``, ``<kbd> </kbd>``), a
span crossing a blank line (``kbd_spans_blank_line`` —
renderers end the paragraph there, so the key usually
swallows far more than intended), a ``<kbd>`` nested
inside another ``<kbd>`` (``nested_kbd`` — one key per
span keeps shortcuts portable, so write
``<kbd>Ctrl</kbd>+<kbd>C</kbd>``, not one span around
both), and content longer than 32 characters of plain
text (``overlong_kbd`` — a key name, not a sentence; the
limit is :data:`KBD_MAX_TEXT_LENGTH`). A span may wrap
across a line break inside its paragraph, and markup
inside a span (``<kbd><b>Ctrl</b></kbd>``, inline code,
a link) contributes its plain text.

Frontmatter, fenced code blocks, inline code (including
code inside a span, which stays part of the span's text),
HTML comments, other HTML tags and their attributes, link
destinations and other URLs, and backslash-escaped tags
(``\\<kbd>`` shown as an example) are skipped — a key
shown as an example is not a key. ``--strict`` turns any
issue into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with
``subscripts``/``superscripts``; every Markdown file under
it is scanned), or a single ``.md``/``.markdown`` file.
Keys are checked per file: nothing carries across files.
Symlinks are never followed — a symlinked ``PATH``, file,
or folder is refused or skipped — and caches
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

import html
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

#: Span kinds, by opening-tag shape, as named on each span.
KBD_KINDS = ("plain", "attributed")

#: Longest plain text a single key span may hold before it
#: is reported as overlong: a key name, not a sentence.
KBD_MAX_TEXT_LENGTH = 32

_BLANK_QUOTE_RE = re.compile(r"^ {0,3}(?:>[ \t]?)+$")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")
# Places where a ``<kbd>`` is not prose key markup: other
# HTML tags (attributes included, so a ``<kbd>`` quoted in
# an attribute value is text) and URL-bearing places
# (link/image destinations, reference-definition
# destinations, autolinks, bare URLs). Group 1, where
# present, is the part to blank; link text stays checked,
# so ``[<kbd>Ctrl</kbd>](url)`` still counts its key, and
# a footnote definition's text is prose, so only a plain
# reference destination is blanked, never ``[^1]:`` text.
_MASK_RES = (
    re.compile(r"</?(?!kbd(?=[\s>/=]))[A-Za-z]"
               r"(?:[^>\"'\n]|\"[^\"]*\"|'[^']*')*>",
               re.IGNORECASE),
    re.compile(r"\]\(\s*(<[^>\n]*>|[^\s)]+)"),
    re.compile(r"(?m)^ {0,3}\[(?!\^)[^\]\n]+\]:[ \t]*"
               r"(<[^>\n]*>|\S+)"),
    re.compile(r"<[A-Za-z][A-Za-z0-9+.-]{1,31}:[^<>\s]*>"),
    re.compile(r"<[^<>\s]+@[^<>\s]+>"),
    re.compile(r"\b(?:https?|ftp)://[^\s<>()\[\]{}|\"']+"),
    re.compile(r"\bwww\.[^\s<>()\[\]{}|\"']+"),
)
# A spaced tag renders as literal text, never as a key.
_SPACED_TAG_RE = re.compile(
    r"<[ \t]+/?[ \t]*kbd(?=[\s>/])[^>\n]*>"
    r"|</[ \t]+kbd(?=[\s>/])[^>\n]*>", re.IGNORECASE)
_OPEN_RE = re.compile(r"<kbd(?=[\s>/=])", re.IGNORECASE)
_CLOSE_RE = re.compile(r"</kbd(?=[\s>/])((?:[^>\"']|\"[^\"]*\""
                       r"|'[^']*')*)>", re.IGNORECASE)
# One well-formed attribute: a name, optionally with an
# unquoted, single-quoted, or double-quoted value.
_ATTR_RE = re.compile(
    r"[A-Za-z_:][A-Za-z0-9_:.\-]*"
    r"(?:[ \t]*=[ \t]*(?:\"[^\"]*\"|'[^']*'"
    r"|[^\s\"'`=<>]+))?")
# A backslash escape in Markdown text.
_ESCAPE_RE = re.compile(r"\\([!\"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~])")


@dataclass
class KbdIssue:
    """One defect in the kbd spans: what, and where."""

    line: int  # 1-based
    kind: str  # unbalanced_kbd | empty_kbd
    #            | kbd_spans_blank_line | nested_kbd
    #            | overlong_kbd | malformed_kbd
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class KbdSpan:
    """One Markdown ``<kbd>`` span in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based line of the opening tag
    end_line: int  # 1-based line of the closing tag
    column: int  # 1-based column of the opening tag
    marker: str  # opening tag as written, e.g. "<kbd class=\"key\">"
    attributes: str  # attribute text, whitespace collapsed; "" if none
    text: str  # plain inner text, whitespace collapsed

    @property
    def kind(self) -> str:
        return "attributed" if self.attributes else "plain"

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
            "attributes": self.attributes,
            "text": self.text,
            "words": self.words,
            "empty": self.empty,
        }


@dataclass
class KbdFile:
    """One Markdown file's kbd spans and issues."""

    path: str  # root-relative POSIX path; the file name for one file
    spans: list[KbdSpan] = field(default_factory=list)
    issues: list[KbdIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "spans": [span.to_dict() for span in self.spans],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class KbdReport:
    """Kbd spans of one file, one skill, or a library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[KbdFile] = field(default_factory=list)

    @property
    def spans(self) -> list[KbdSpan]:
        return [span for file in self.files for span in file.spans]

    @property
    def issues(self) -> list[KbdIssue]:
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
            "plain": sum(1 for span in spans
                         if span.kind == "plain"),
            "attributed": sum(1 for span in spans
                              if span.kind == "attributed"),
            "empty": sum(1 for issue in self.issues
                         if issue.kind == "empty_kbd"),
            "unbalanced": sum(
                1 for issue in self.issues
                if issue.kind == "unbalanced_kbd"),
            "blank_line_spans": sum(
                1 for issue in self.issues
                if issue.kind == "kbd_spans_blank_line"),
            "nested": sum(1 for issue in self.issues
                          if issue.kind == "nested_kbd"),
            "overlong": sum(1 for issue in self.issues
                            if issue.kind == "overlong_kbd"),
            "malformed": sum(1 for issue in self.issues
                             if issue.kind == "malformed_kbd"),
            "files_without_kbd": sum(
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
class _Tag:
    """One ``<kbd>``/``</kbd>`` tag while scanning a file."""

    start: int  # offset in the joined masked text
    end: int  # offset just past the tag
    line: int  # 1-based
    column: int  # 1-based
    marker: str  # tag as written, whitespace collapsed
    attributes: str = ""  # opening tags only


def _mask_non_prose(text: str) -> str:
    """Blank code spans and non-prose places in *text*.

    Comments are already blanked by the caller (a comment
    shown as inline code is text, so comments go first, with
    code spans protected). What remains is prose, where kbd
    tags count — except inside another HTML tag or a URL,
    where a ``<kbd>`` is quoted text, not a key.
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
    HTML comments and tags go entirely. Entities are read
    as the character they name (``&lt;`` is the ``<`` key)
    and a backslash-escaped punctuation mark is text.
    """
    # Code inside the span is literal text, so it is
    # sheltered before comments and tags are dropped: a
    # ``</kbd>`` shown as code stays the span's text.
    codes: list[str] = []

    def shelter(match: re.Match) -> str:
        codes.append(match.group(2))
        return f"\x00{len(codes) - 1}\x00"

    text = re.sub(r"(`+)(.+?)\1", shelter, raw, flags=re.DOTALL)
    text = _COMMENT_RE.sub("", text)
    text = re.sub(r"(?m)^[ \t]*(?:>[ \t]?)+", "", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = _TAG_RE.sub("", text)
    text = text.replace("`", "")
    text = _ESCAPE_RE.sub(r"\1", text)
    text = html.unescape(text)
    for number, code in enumerate(codes):
        text = text.replace(f"\x00{number}\x00", code)
    return " ".join(text.split())


def _attributes_ok(attributes: str) -> bool:
    """True when *attributes* is a run of well-formed
    HTML attributes (possibly none at all)."""
    rest = attributes.strip()
    while rest:
        match = _ATTR_RE.match(rest)
        if not match or not match.group(0):
            return False
        rest = rest[match.end():].strip()
    return True


def check_kbd(text: str, *, source: str = "") -> KbdFile:
    """The kbd spans in one Markdown document, spans checked.

    Each span is tagged with *source*. Unbalanced tags,
    empty spans, spans crossing a blank line, nested
    spans, overlong content, and malformed tags are
    issues. Tag names are case-insensitive and well-formed
    attributes are allowed and recorded. Frontmatter,
    fenced code, inline code, HTML comments, other tags,
    URLs, and escaped tags are skipped.
    """
    lines = text.splitlines()
    visible = _visible_lines(lines)
    file = KbdFile(path=source)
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

    def shown(tag: str) -> str:
        return tag if len(tag) <= 40 else tag[:37].rstrip() + "…"

    def malformed(line: int, message: str) -> None:
        file.issues.append(KbdIssue(
            line=line, kind="malformed_kbd", message=message))

    stack: list[_Tag] = []

    def add_span(opener: _Tag, closer: _Tag) -> None:
        raw = joined_base[opener.end:closer.start]
        plain = _plain_inner(raw)
        file.spans.append(KbdSpan(
            source=source, line=opener.line,
            end_line=closer.line, column=opener.column,
            marker=opener.marker,
            attributes=opener.attributes, text=plain))
        if not plain:
            file.issues.append(KbdIssue(
                line=opener.line, kind="empty_kbd",
                message=f"empty kbd span "
                        f"{shown(opener.marker + '</kbd>')!r} "
                        "has nothing inside it; give it the "
                        "key name or remove the tags"))
        elif len(plain) > KBD_MAX_TEXT_LENGTH:
            file.issues.append(KbdIssue(
                line=opener.line, kind="overlong_kbd",
                message=f"kbd span opened on line "
                        f"{opener.line} holds {len(plain)} "
                        f"characters ({plain[:40]!r}…), over "
                        f"the {KBD_MAX_TEXT_LENGTH}-character "
                        "key limit; one key per span, as in "
                        "'<kbd>Ctrl</kbd>+<kbd>C</kbd>'"))
        if any(opener.line < brk < closer.line
               for brk in breaks):
            file.issues.append(KbdIssue(
                line=opener.line,
                kind="kbd_spans_blank_line",
                message=f"kbd span {shown(opener.marker)!r} "
                        f"opened on line {opener.line} spans "
                        "a blank line before closing on line "
                        f"{closer.line}; close it inside its "
                        "paragraph or repeat the tags"))

    index = 0
    while index < len(joined):
        if joined[index] != "<" or _escaped(joined, index):
            index += 1
            continue
        line = line_of(index)
        column = index - line_starts[line - 1] + 1
        spaced = _SPACED_TAG_RE.match(joined, index)
        if spaced:
            tag = " ".join(spaced.group(0).split())
            malformed(
                line,
                f"malformed kbd tag {shown(tag)!r} has a "
                "space after '<', so renderers leave it "
                "standing as literal text; write '<kbd>' "
                "or '</kbd>' with no space")
            index = spaced.end()
            continue
        closer = _CLOSE_RE.match(joined, index)
        if closer:
            tag = _Tag(start=index, end=closer.end(), line=line,
                       column=column,
                       marker=" ".join(closer.group(0).split()))
            extra = closer.group(1).strip()
            if extra:
                malformed(
                    line,
                    f"malformed closing tag {shown(tag.marker)!r} "
                    "carries attributes, which closing tags "
                    "may not; write '</kbd>'")
            if stack:
                add_span(stack.pop(), tag)
            else:
                file.issues.append(KbdIssue(
                    line=line, kind="unbalanced_kbd",
                    message="unbalanced '</kbd>' closes "
                            "nothing; add the opening '<kbd>' "
                            "or remove the tag"))
            index = closer.end()
            continue
        opener = _OPEN_RE.match(joined, index)
        if not opener:
            index += 1
            continue
        # Find the '>' that ends the opening tag, honouring
        # quoted attribute values that may contain one.
        cursor = opener.end()
        quote = ""
        while cursor < len(joined):
            char = joined[cursor]
            if quote:
                if char == quote:
                    quote = ""
            elif char in "\"'":
                quote = char
            elif char == ">":
                break
            cursor += 1
        if cursor >= len(joined):
            malformed(
                line,
                "malformed kbd tag '<kbd' never ends with "
                "'>'; finish the tag or remove it")
            break
        raw_tag = joined_base[index:cursor + 1]
        marker = " ".join(raw_tag.split())
        attributes = " ".join(
            joined_base[opener.end():cursor].split())
        if attributes.endswith("/"):
            malformed(
                line,
                f"malformed kbd tag {shown(marker)!r} is "
                "self-closing, but kbd is not a void "
                "element; write '<kbd>key</kbd>'")
            index = cursor + 1
            continue
        if not _attributes_ok(attributes):
            malformed(
                line,
                f"malformed kbd tag {shown(marker)!r} has "
                "attributes that are not well-formed "
                "(name, name=value, or name=\"value\"); "
                "fix them or write a bare '<kbd>'")
        if stack:
            file.issues.append(KbdIssue(
                line=line, kind="nested_kbd",
                message=f"nested kbd span {shown(marker)!r} "
                        f"sits inside the kbd span opened on "
                        f"line {stack[-1].line}; one key per "
                        "span keeps shortcuts portable, as "
                        "in '<kbd>Ctrl</kbd>+<kbd>C</kbd>'"))
        stack.append(_Tag(start=index, end=cursor + 1,
                          line=line, column=column,
                          marker=marker,
                          attributes=attributes))
        index = cursor + 1
    for opener in stack:
        file.issues.append(KbdIssue(
            line=opener.line, kind="unbalanced_kbd",
            message=f"unbalanced {shown(opener.marker)!r} "
                    "never closes; add the closing "
                    "'</kbd>' or remove the tag"))

    file.spans.sort(key=lambda span: (span.line, span.column,
                                      span.end_line))
    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _kbd_file(path: Path, label: str) -> KbdFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return KbdFile(path=label,
                       error=f"could not read: {exc}")
    file = check_kbd(text, source=label)
    file.path = label
    return file


def build_kbd(path: str | Path) -> KbdReport:
    """Check kbd spans in the file, skill, or library at *path*.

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
        return KbdReport(
            path=str(path), kind="file",
            files=[_kbd_file(root, root.name)])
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
    return KbdReport(
        path=str(path), kind=kind,
        files=[_kbd_file(candidate,
                         candidate.relative_to(root).as_posix())
               for candidate in candidates])


def render_kbd(report: KbdReport) -> str:
    """The report as text: one section per file, each span with
    its line range, opening tag, kind, and a preview of its text."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['spans']} span(s), "
             f"{summary['plain']} plain, "
             f"{summary['attributed']} attributed, "
             f"{summary['empty']} empty, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    flags = {"unbalanced_kbd": "[unbalanced]",
             "empty_kbd": "[empty]",
             "kbd_spans_blank_line": "[spans blank line]",
             "nested_kbd": "[nested]",
             "overlong_kbd": "[overlong]",
             "malformed_kbd": "[malformed]"}
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.spans)} span(s), "
                     f"{len(file.issues)} issue(s)")
        if not file.spans:
            lines.append("  (no kbd spans)")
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


def _is_source(report: KbdReport, destination: Path) -> bool:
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


def write_kbd(report: KbdReport, output: str | Path, *,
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
            if as_json else render_kbd(report))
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
