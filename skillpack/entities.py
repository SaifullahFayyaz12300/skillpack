"""Inventory Markdown/HTML entities and check entity health.

``inline-code`` checks the code inside the prose, but nothing
looks at the entities — the ``&amp;``, ``&mdash;``, and
``&#169;`` spellings a writer uses for characters Markdown or
HTML would otherwise swallow. One typo (``&ampp;``) renders
literally for every reader, a missing semicolon (``&copy
2026``) renders only by some parsers' mercy, and a bare
``&`` is at best luck. ``entities`` is that close look, over
every Markdown file under a skill folder or a library
directory (or one single Markdown file)::

    skills/alpha (skill): 2 file(s), 5 entities, 3 named, 1 numeric, 1 hex, 3 valid, 2 issue(s), 0 error(s)
    SKILL.md — 5 entities, 2 issue(s)
      line 9 &amp; '&' [named]
      line 11 &#169; '©' [numeric]
      line 13 &#x2014; '—' [hex]
      line 15 &foo; '' [named] [invalid]
      line 17 &copy '©' [named] [invalid]
      issue line 15 [unknown]: unknown named entity '&foo;' is not an HTML entity; check the spelling
      issue line 17 [missing semicolon]: entity '&copy' is missing its semicolon; write '&copy;'

Every entity attempt is listed with its line, column, kind
(named, numeric, or hex), the text as written, and the
character it decodes to. Defects are reported as issues with
line numbers: an unknown named entity
(``unknown_named_entity`` — ``&foo;``, or a case slip such as
``&Amp;``), a malformed numeric or hex entity
(``malformed_entity`` — ``&#;``, ``&#xZZ;``, ``&#12a;``,
``&123;`` with its ``#`` missing, an empty ``&;``, or a
code point that cannot stand: zero, a surrogate, a control
character, a noncharacter, or past U+10FFFF), a missing semicolon where one
was clearly intended (``missing_semicolon`` — a known name
such as ``&copy`` before a space, ``&copy2026``, ``&#169``
or ``&#xA9`` with no ``;``), and a bare ampersand that
should be ``&amp;`` (``bare_ampersand`` — ``Tom & Jerry``,
``fish &chips``).

Ordinary prose stays clean: an ampersand inside a word is an
abbreviation, not an entity (``M&E``, ``R&D``), a query
string is a URL, not prose (``?a=1&b=2``, in a link
destination, an autolink, a bare URL, a reference
definition, or an ``href``/``src`` attribute), ``&&`` is an
operator, and a single letter after ``&`` (``&D``) is left
alone. Frontmatter, fenced code blocks, inline code, HTML
comments, and backslash-escaped ampersands (``\\&amp;``)
are skipped — an entity shown as an example is not an
entity. ``--strict`` turns any issue into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with
``inline-code``/``emphasis``; every Markdown file under it
is scanned), or a single ``.md``/``.markdown`` file.
Entities are checked per file: nothing carries across
files. Symlinks are never followed — a symlinked ``PATH``,
file, or folder is refused or skipped — and caches
(``__pycache__``, ``.git``, ``.pytest_cache``) are excluded.
A file that cannot be read as UTF-8 is reported as an error
on that file and never stops the rest; a missing path, a
non-Markdown file, or a library with no skill folders is
an error for the whole command. Nothing is written unless
an output file is given, and that write is atomic
(temporary file in the same folder, then rename, keeping
an existing file's permissions), refuses a symlinked
destination, and refuses to overwrite any scanned source
file — a report must never destroy the document it checks.
"""

from __future__ import annotations

import difflib
import html
import json
import os
import re
import stat
import tempfile
from dataclasses import dataclass, field
from html.entities import html5 as _HTML5
from pathlib import Path

from .core import SkillpackError
from .images import _visible_lines
from .inlinecode import _escaped, _span_ranges
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .validate import SKILL_FILENAME

#: Entity kinds, as named on each entity.
ENTITY_KINDS = ("named", "numeric", "hex")

# Named entities that require the semicolon, name -> decoded
# text, and the legacy names HTML also accepts without one.
_NAMED = {key[:-1]: value for key, value in _HTML5.items()
          if key.endswith(";")}
_LEGACY = {key: value for key, value in _HTML5.items()
           if not key.endswith(";")}

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*")
# URL-bearing places where '&' separates parameters, not prose:
# link/image destinations, reference definitions (not footnote
# definitions, whose text is prose), href/src/action values,
# autolinks, and bare URLs. Group 1, where present, is the
# part to blank; link titles and alt text stay checked.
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


@dataclass
class EntityIssue:
    """One defect in the entities: what, and where."""

    line: int  # 1-based
    kind: str  # unknown_named_entity | malformed_entity
    #            | missing_semicolon | bare_ampersand
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class Entity:
    """One Markdown/HTML entity attempt in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based
    column: int  # 1-based column of the '&'
    text: str  # as written, e.g. '&amp;', '&#169;', '&copy'
    name: str  # 'amp', '#169', '#xA9', or '' for '&;'
    kind: str  # named | numeric | hex
    decoded: str | None  # the character(s) it stands for
    valid: bool

    @property
    def codepoint(self) -> int | None:
        if self.decoded is not None and len(self.decoded) == 1:
            return ord(self.decoded)
        return None

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "column": self.column,
            "text": self.text,
            "name": self.name,
            "kind": self.kind,
            "decoded": self.decoded,
            "codepoint": self.codepoint,
            "valid": self.valid,
        }


@dataclass
class EntitiesFile:
    """One Markdown file's entities and issues."""

    path: str  # root-relative POSIX path; the file name for one file
    entities: list[Entity] = field(default_factory=list)
    issues: list[EntityIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "entities": [entity.to_dict()
                         for entity in self.entities],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class EntitiesReport:
    """Entities of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[EntitiesFile] = field(default_factory=list)

    @property
    def entities(self) -> list[Entity]:
        return [entity for file in self.files
                for entity in file.entities]

    @property
    def issues(self) -> list[EntityIssue]:
        return [issue for file in self.files
                for issue in file.issues]

    @property
    def any_issues(self) -> bool:
        return any(file.issues for file in self.files)

    @property
    def summary(self) -> dict:
        entities = self.entities
        return {
            "files": len(self.files),
            "entities": len(entities),
            "named": sum(1 for entity in entities
                         if entity.kind == "named"),
            "numeric": sum(1 for entity in entities
                           if entity.kind == "numeric"),
            "hex": sum(1 for entity in entities
                       if entity.kind == "hex"),
            "valid": sum(1 for entity in entities if entity.valid),
            "unknown": sum(
                1 for issue in self.issues
                if issue.kind == "unknown_named_entity"),
            "malformed": sum(
                1 for issue in self.issues
                if issue.kind == "malformed_entity"),
            "missing_semicolon": sum(
                1 for issue in self.issues
                if issue.kind == "missing_semicolon"),
            "bare_ampersands": sum(
                1 for issue in self.issues
                if issue.kind == "bare_ampersand"),
            "files_without_entities": sum(
                1 for file in self.files
                if not file.entities and not file.error),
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

    A comment written as inline code (`` `<!-- &foo; -->` ``)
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
    markup, where entities count — except inside a URL,
    where ``&`` separates query parameters.
    """
    text = _blank(text, _span_ranges(text))
    for pattern in _MASK_RES:
        ranges = []
        for match in pattern.finditer(text):
            group = 1 if match.lastindex else 0
            ranges.append(match.span(group))
        text = _blank(text, ranges)
    return text


def _codepoint_problem(value: int) -> str | None:
    """Why *value* cannot stand as a character, or None."""
    if value == 0:
        return "code point zero is not a character"
    if value > 0x10FFFF:
        return f"U+{value:X} is past the last code point U+10FFFF"
    if 0xD800 <= value <= 0xDFFF:
        return f"U+{value:X} is a surrogate, not a character"
    if (value < 0x20 and value not in (0x09, 0x0A, 0x0D)) \
            or value == 0x7F:
        return f"U+{value:04X} is a control character"
    if 0xFDD0 <= value <= 0xFDEF \
            or (value & 0xFFFE) == 0xFFFE:
        return f"U+{value:X} is a noncharacter, not text"
    return None


def check_entities(text: str, *,
                   source: str = "") -> EntitiesFile:
    """The entities in one Markdown document, checked.

    Each entity is tagged with *source*. Unknown named
    entities, malformed numeric/hex entities, missing
    semicolons, and bare ampersands are issues. Frontmatter,
    fenced code, inline code, HTML comments, URLs, and
    escaped ampersands are skipped.
    """
    lines = text.splitlines()
    visible = _visible_lines(lines)
    masked = ["" if line is None else line for line in visible]
    joined = _mask_non_prose(
        _mask_comments_outside_code("\n".join(masked)))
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

    file = EntitiesFile(path=source)

    def add_entity(start: int, written: str, name: str,
                   kind: str, decoded: str | None,
                   valid: bool) -> None:
        line = line_of(start)
        file.entities.append(Entity(
            source=source, line=line,
            column=start - line_starts[line - 1] + 1,
            text=written, name=name, kind=kind,
            decoded=decoded, valid=valid))

    def add_issue(start: int, kind: str, message: str) -> None:
        file.issues.append(EntityIssue(
            line=line_of(start), kind=kind, message=message))

    index = 0
    while index < len(joined):
        if joined[index] != "&" or _escaped(joined, index):
            index += 1
            continue
        start = index
        before = joined[start - 1] if start else ""
        after = joined[start + 1] if start + 1 < len(joined) else ""
        if after == "&" or before == "&":
            index += 1  # '&&' is an operator, not prose
            continue
        if after == "#":
            index = _check_numeric(joined, start, add_entity,
                                   add_issue)
            continue
        word_match = _WORD_RE.match(joined, start + 1)
        if word_match:
            word = word_match.group(0)
            end = word_match.end()
            following = joined[end] if end < len(joined) else ""
            if following == ";":
                written = joined[start:end + 1]
                if word in _NAMED:
                    add_entity(start, written, word, "named",
                               _NAMED[word], True)
                else:
                    add_entity(start, written, word, "named",
                               None, False)
                    hint = ""
                    close = ([word.lower()]
                             if word.lower() in _NAMED else
                             difflib.get_close_matches(
                                 word, _NAMED, n=1, cutoff=0.8))
                    if close:
                        hint = f"; did you mean '&{close[0]};'?"
                    add_issue(
                        start, "unknown_named_entity",
                        f"unknown named entity {written!r} is not "
                        f"an HTML entity; check the spelling{hint}")
                index = end + 1
                continue
            if following == "=":
                index += 1  # a query string: '?a=1&b=2'
                continue
            if word in _NAMED:
                written = joined[start:end]
                add_entity(start, written, word, "named",
                           _NAMED[word], False)
                add_issue(
                    start, "missing_semicolon",
                    f"entity {written!r} is missing its "
                    f"semicolon; write '&{word};'")
                index = end
                continue
            legacy = max(
                (name for name in _LEGACY
                 if word.startswith(name)
                 and word[len(name):len(name) + 1].isdigit()),
                key=len, default=None)
            if legacy is not None:
                written = "&" + legacy
                add_entity(start, written, legacy, "named",
                           _LEGACY[legacy], False)
                add_issue(
                    start, "missing_semicolon",
                    f"entity {written!r} is missing its "
                    f"semicolon; write '&{legacy};'")
                index = start + 1 + len(legacy)
                continue
            if before.isalnum() or len(word) == 1:
                index += 1  # 'M&E', 'R&D', '&D': abbreviations
                continue
            add_issue(
                start, "bare_ampersand",
                f"bare ampersand before {word!r}; write "
                f"'&amp;{word}' or '&amp; {word}'")
            index += 1
            continue
        if after == ";":
            add_entity(start, "&;", "", "named", None, False)
            add_issue(
                start, "malformed_entity",
                "empty entity '&;' names nothing; write the "
                "entity name or '&amp;'")
            index = start + 2
            continue
        if after.isdigit():
            end = start + 1
            while end < len(joined) and joined[end].isdigit():
                end += 1
            if end < len(joined) and joined[end] == ";":
                written = joined[start:end + 1]
                digits = joined[start + 1:end]
                add_entity(start, written, digits, "numeric",
                           None, False)
                add_issue(
                    start, "malformed_entity",
                    f"malformed entity {written!r} is missing "
                    f"its '#'; write '&#{digits};'")
                index = end + 1
                continue
            if before.isalnum():
                index += 1
                continue
            add_issue(
                start, "bare_ampersand",
                "bare ampersand; write '&amp;'")
            index += 1
            continue
        if after == "=":
            index += 1  # '&=' is an operator, not prose
            continue
        add_issue(
            start, "bare_ampersand",
            "bare ampersand; write '&amp;'")
        index += 1
    file.entities.sort(key=lambda entity: (entity.line,
                                           entity.column))
    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _check_numeric(text: str, start: int, add_entity,
                   add_issue) -> int:
    """Check the ``&#...`` at *start*; return the next index."""
    position = start + 2
    is_hex = position < len(text) and text[position] in "xX"
    if is_hex:
        position += 1
    kind = "hex" if is_hex else "numeric"
    digit_start = position
    valid_digits = "0123456789abcdefABCDEF" if is_hex \
        else "0123456789"
    while position < len(text) and text[position] in valid_digits:
        position += 1
    digits = text[digit_start:position]
    if not digits:
        # '&#;', '&#x;', '&#xZZ;', '&#-5;': clearly an entity
        # attempt when a ';' closes a short run; a bare '&#'
        # before a space is malformed either way.
        end = position
        while end < len(text) and end - start <= 12 \
                and not text[end].isspace() and text[end] != ";":
            end += 1
        if end < len(text) and text[end] == ";":
            written = text[start:end + 1]
            add_entity(start, written, written[1:-1], kind,
                       None, False)
            add_issue(
                start, "malformed_entity",
                f"malformed {'hex' if is_hex else 'numeric'} "
                f"entity {written!r} has no "
                f"{'hex digits' if is_hex else 'digits'}; write "
                f"a code point such as "
                f"{'&#xA9;' if is_hex else '&#169;'}")
            return end + 1
        written = text[start:position]
        add_entity(start, written, written[1:], kind, None, False)
        add_issue(
            start, "malformed_entity",
            f"malformed {'hex' if is_hex else 'numeric'} entity "
            f"{written!r} has no "
            f"{'hex digits' if is_hex else 'digits'}; write a "
            f"code point such as "
            f"{'&#xA9;' if is_hex else '&#169;'}")
        return position
    name = "#" + ("x" if is_hex else "") + digits
    following = text[position] if position < len(text) else ""
    if following != ";":
        # '&#12a;' is malformed (a ';' closes junk), while
        # '&#169a' or '&#169 ' is a missing semicolon.
        end = position
        while end < len(text) and text[end].isalnum():
            end += 1
        if end > position and end < len(text) and text[end] == ";":
            written = text[start:end + 1]
            add_entity(start, written, written[1:-1], kind,
                       None, False)
            add_issue(
                start, "malformed_entity",
                f"malformed {'hex' if is_hex else 'numeric'} "
                f"entity {written!r} has "
                f"{text[position:end]!r} where its semicolon "
                f"belongs; write '&{name};'")
            return end + 1
        written = text[start:position]
        decoded = _decode_numeric(digits, is_hex)
        add_entity(start, written, name, kind, decoded, False)
        add_issue(
            start, "missing_semicolon",
            f"entity {written!r} is missing its semicolon; "
            f"write '&{name};'")
        return position
    written = text[start:position + 1]
    stripped = digits.lstrip("0") or "0"
    limit = 6 if is_hex else 7
    value = None
    problem = None
    if len(stripped) > limit:
        problem = "the code point is past the last code point " \
                  "U+10FFFF"
    else:
        value = int(stripped, 16 if is_hex else 10)
        problem = _codepoint_problem(value)
    if problem is not None:
        add_entity(start, written, name, kind, None, False)
        add_issue(
            start, "malformed_entity",
            f"malformed {'hex' if is_hex else 'numeric'} entity "
            f"{written!r}: {problem}")
    else:
        # html.unescape applies HTML's own mapping for the
        # C1 range (&#128; is the euro sign, not a control).
        add_entity(start, written, name, kind,
                   html.unescape(written), True)
    return position + 1


def _decode_numeric(digits: str, is_hex: bool) -> str | None:
    """The character *digits* stands for, or None if none."""
    stripped = digits.lstrip("0") or "0"
    if len(stripped) > (6 if is_hex else 7):
        return None
    value = int(stripped, 16 if is_hex else 10)
    if _codepoint_problem(value) is not None:
        return None
    return html.unescape(
        f"&#{'x' if is_hex else ''}{digits};")


def _entities_file(path: Path, label: str) -> EntitiesFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return EntitiesFile(path=label,
                            error=f"could not read: {exc}")
    file = check_entities(text, source=label)
    file.path = label
    return file


def build_entities(path: str | Path) -> EntitiesReport:
    """Check entities in the file, skill, or library at *path*.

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
        return EntitiesReport(
            path=str(path), kind="file",
            files=[_entities_file(root, root.name)])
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
    return EntitiesReport(
        path=str(path), kind=kind,
        files=[_entities_file(candidate,
                              candidate.relative_to(root)
                              .as_posix())
               for candidate in candidates])


def render_entities(report: EntitiesReport) -> str:
    """The report as text: one section per file, each entity
    with its line, text as written, decoded character, kind."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['entities']} entities, "
             f"{summary['named']} named, "
             f"{summary['numeric']} numeric, "
             f"{summary['hex']} hex, "
             f"{summary['valid']} valid, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    flags = {"unknown_named_entity": "[unknown]",
             "malformed_entity": "[malformed]",
             "missing_semicolon": "[missing semicolon]",
             "bare_ampersand": "[bare ampersand]"}
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.entities)} "
                     f"entities, {len(file.issues)} issue(s)")
        if not file.entities:
            lines.append("  (no entities)")
        for entity in file.entities:
            decoded = entity.decoded or ""
            line = (f"  line {entity.line} {entity.text} "
                    f"{decoded!r} [{entity.kind}]")
            if not entity.valid:
                line += " [invalid]"
            lines.append(line)
        for issue in file.issues:
            lines.append(f"  issue line {issue.line} "
                         f"{flags[issue.kind]}: {issue.message}")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: EntitiesReport, destination: Path) -> bool:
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


def write_entities(report: EntitiesReport,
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
            else render_entities(report))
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
