"""Inventory Markdown blockquotes and check blockquote health.

``lists`` checks the steps inside a skill and ``headings`` the
hierarchy above them, but nothing looks at the quoted material —
the example prompts, lock templates, and callouts skills lean on
to show exact wording. ``blockquotes`` is that close look, over
every Markdown file under a skill folder or a library directory
(or one single Markdown file)::

    skills/alpha (skill): 2 file(s), 3 blockquote(s), 9 quoted line(s), 1 nested, 1 alert(s), 1 empty, 3 issue(s), 0 error(s)
    SKILL.md — 3 blockquote(s), 3 issue(s)
      lines 9-11 depth 1 'Say exactly this.' [alert: NOTE]
      lines 13-13 depth 1 '' [empty]
      lines 15-16 depth 3 'Deep quote' [depth jump]
      issue line 13: blockquote has no text; give it content or remove it
      issue line 16: blockquote depth jumps from 1 to 3, skipping a level; add the missing '>' level or reduce the depth

A blockquote is a run of quoted lines: up to three leading
spaces, then one ``>`` marker per nesting level (``>``, ``> >``,
and ``>>`` all count), each optionally followed by one space.
A plain paragraph line straight after a quoted text line is a
lazy continuation and belongs to the quote, as renderers treat
it; a blank line, a heading, a list, or any other block ends the
quote, and a quoted blank line (a bare ``>``) keeps a
multi-paragraph quote together. A GitHub alert — ``[!NOTE]``,
``[!TIP]``, ``[!IMPORTANT]``, ``[!WARNING]``, or ``[!CAUTION]``
alone on the first quoted line at depth 1 — is recognised and
named on its blockquote.

Defects are reported as issues with line numbers: a blockquote
with no text at all (``empty_blockquote``, including an alert
marker with no body under it), a nesting depth that jumps by
more than one level (``depth_jump`` — a quote that starts at
``>>``, or ``>`` straight to ``>>>``; coming back up any number
of levels is fine), a marker run into its text with no space
(``missing_space`` — ``>text`` renders, but reads as a typo and
hides where the quote starts; compact nesting such as
``>> text`` is fine, only the innermost marker is checked), an
alert marker GitHub does not recognise (``unknown_alert`` —
``[!FOO]``, or a lowercase ``[!note]``), and a recognised alert
marker where GitHub will not honour it (``misplaced_alert`` —
not alone on the first quoted line, or nested). Frontmatter,
fenced code blocks, indented code (four or more spaces before
the marker), and HTML comments are skipped — a quote shown as
an example is not a quote. ``--strict`` turns any issue into
exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with
``lists``/``headings``; every Markdown file under it is
scanned), or a single ``.md``/``.markdown`` file. Blockquotes
are checked per file: nothing carries across files. Symlinks
are never followed — a symlinked ``PATH``, file, or folder is
refused or skipped — and caches (``__pycache__``, ``.git``,
``.pytest_cache``) are excluded. A file that cannot be read as
UTF-8 is reported as an error on that file and never stops the
rest; a missing path, a non-Markdown file, or a library with
no skill folders is an error for the whole command. Nothing
is written unless an output file is given, and that write is
atomic (temporary file in the same folder, then rename,
keeping an existing file's permissions), refuses a symlinked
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
from .images import _mask_comments, _visible_lines
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .toc import _plain_text
from .validate import SKILL_FILENAME

#: GitHub alert types, as written in ``[!NOTE]`` and friends.
ALERT_TYPES = ("NOTE", "TIP", "IMPORTANT", "WARNING", "CAUTION")

# A quoted line: up to three spaces, then the marker run. The
# markers themselves are peeled one at a time in _parse_quote.
_QUOTE_RE = re.compile(r"^ {0,3}>")
_ALERT_RE = re.compile(r"^\[!(?P<type>[A-Za-z]+)\](?P<rest>.*)$")
_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
_THEMATIC_RE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_LIST_RE = re.compile(
    r"^ {0,3}(?:[-*+]|\d{1,9}[.)])(?:[ \t]+|[ \t]*$)")
_SETEXT_RE = re.compile(r"^ {0,3}=+[ \t]*$")


@dataclass
class BlockquoteIssue:
    """One defect in a blockquote: what, and where."""

    line: int  # 1-based
    kind: str  # empty_blockquote | depth_jump | missing_space
    #            | unknown_alert | misplaced_alert
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class Blockquote:
    """One Markdown blockquote in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    start_line: int  # 1-based line of the first quoted line
    end_line: int  # 1-based line of the last quoted/lazy line
    depth: int  # deepest nesting level reached, 1 = outermost
    quoted_lines: int  # lines carrying a '>' marker
    text: str  # plain text, alert marker stripped; "" if empty
    alert: str | None = None  # recognised GitHub alert type

    @property
    def empty(self) -> bool:
        return not self.text

    @property
    def words(self) -> int:
        return len(self.text.split())

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "depth": self.depth,
            "quoted_lines": self.quoted_lines,
            "text": self.text,
            "words": self.words,
            "empty": self.empty,
            "alert": self.alert,
        }


@dataclass
class BlockquotesFile:
    """One Markdown file's blockquotes and blockquote issues."""

    path: str  # root-relative POSIX path; the file name for one file
    blockquotes: list[Blockquote] = field(default_factory=list)
    issues: list[BlockquoteIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "blockquotes": [quote.to_dict()
                            for quote in self.blockquotes],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class BlockquotesReport:
    """Blockquotes of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[BlockquotesFile] = field(default_factory=list)

    @property
    def blockquotes(self) -> list[Blockquote]:
        return [quote for file in self.files
                for quote in file.blockquotes]

    @property
    def issues(self) -> list[BlockquoteIssue]:
        return [issue for file in self.files
                for issue in file.issues]

    @property
    def any_issues(self) -> bool:
        return any(file.issues for file in self.files)

    @property
    def summary(self) -> dict:
        quotes = self.blockquotes
        return {
            "files": len(self.files),
            "blockquotes": len(quotes),
            "quoted_lines": sum(quote.quoted_lines
                                for quote in quotes),
            "nested": sum(1 for quote in quotes
                          if quote.depth > 1),
            "alerts": sum(1 for quote in quotes if quote.alert),
            "empty": sum(1 for issue in self.issues
                         if issue.kind == "empty_blockquote"),
            "depth_jumps": sum(
                1 for issue in self.issues
                if issue.kind == "depth_jump"),
            "missing_spaces": sum(
                1 for issue in self.issues
                if issue.kind == "missing_space"),
            "unknown_alerts": sum(
                1 for issue in self.issues
                if issue.kind == "unknown_alert"),
            "misplaced_alerts": sum(
                1 for issue in self.issues
                if issue.kind == "misplaced_alert"),
            "files_without_blockquotes": sum(
                1 for file in self.files
                if not file.blockquotes and not file.error),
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


def _parse_quote(line: str) -> tuple[int, str, bool] | None:
    """Parse a quoted *line*.

    Returns ``(depth, content, missing_space)`` — the nesting
    depth, the text past the markers, and whether the innermost
    marker runs into its text — or ``None`` when the line is not
    a quoted line (no marker, or indented code).
    """
    if not _QUOTE_RE.match(line):
        return None
    rest = line.lstrip(" ")
    depth = 0
    missing_space = False
    while rest.startswith(">"):
        depth += 1
        rest = rest[1:]
        if rest.startswith(">"):
            continue  # compact nesting: >> text
        if rest[:1] in (" ", "\t"):
            # One optional space belongs to the marker; any
            # further indent is content indent. A following
            # marker after that space is the next level.
            rest = rest[1:]
            if rest.startswith(">"):
                continue
        elif rest:
            missing_space = True
        break
    return depth, rest.strip(), missing_space


@dataclass
class _QuoteBuilder:
    """One open blockquote while scanning a file."""

    start_line: int
    end_line: int
    depth: int = 0  # deepest level seen
    last_depth: int = 0  # depth of the previous quoted line
    quoted_lines: int = 0
    texts: list[str] = field(default_factory=list)
    alert: str | None = None
    seen_text: bool = False  # a content line has been seen


def check_blockquotes(text: str, *,
                      source: str = "") -> BlockquotesFile:
    """The blockquotes in one Markdown document, quotes checked.

    Each blockquote is tagged with *source*. Empty quotes,
    nesting depth jumps, markers run into their text, and
    unknown or misplaced GitHub alert markers are issues.
    Frontmatter, fenced and indented code, and HTML comments
    are skipped.
    """
    lines = text.splitlines()
    visible = _mask_comments(_visible_lines(lines))
    file = BlockquotesFile(path=source)
    current: _QuoteBuilder | None = None
    lazy_ok = False  # previous line can take a lazy continuation

    def close() -> None:
        nonlocal current
        if current is None:
            return
        quote = Blockquote(
            source=source, start_line=current.start_line,
            end_line=current.end_line, depth=current.depth,
            quoted_lines=current.quoted_lines,
            text=" ".join(current.texts), alert=current.alert)
        if quote.empty:
            file.issues.append(BlockquoteIssue(
                line=quote.start_line, kind="empty_blockquote",
                message="blockquote has no text; give it content "
                        "or remove it"))
        file.blockquotes.append(quote)
        current = None

    for index, raw_line in enumerate(visible):
        lineno = index + 1
        if raw_line is None:  # frontmatter or fenced code
            close()
            lazy_ok = False
            continue
        line = raw_line.expandtabs(4)
        if not line.strip():
            close()
            lazy_ok = False
            continue
        parsed = _parse_quote(line)
        if parsed is None:
            # A plain paragraph line straight after quoted text
            # is a lazy continuation of the quote; a heading,
            # list, thematic break, or indented code is not.
            indent = len(line) - len(line.lstrip(" "))
            if current is not None and lazy_ok and indent <= 3 \
                    and not _HEADING_RE.match(line) \
                    and not _THEMATIC_RE.match(line) \
                    and not _LIST_RE.match(line) \
                    and not _SETEXT_RE.match(line):
                _add_content(file, current, lineno,
                             current.last_depth, line.strip())
                current.end_line = lineno
                continue
            close()
            lazy_ok = False
            continue
        depth, content, missing_space = parsed
        if current is None:
            current = _QuoteBuilder(start_line=lineno,
                                    end_line=lineno)
        current.end_line = lineno
        current.quoted_lines += 1
        current.depth = max(current.depth, depth)
        if depth > current.last_depth + 1:
            if current.last_depth == 0:
                message = (
                    f"blockquote starts at depth {depth}, "
                    "skipping the outer level; start with one "
                    "'>' or add the missing level")
            else:
                message = (
                    f"blockquote depth jumps from "
                    f"{current.last_depth} to {depth}, skipping "
                    "a level; add the missing '>' level or "
                    "reduce the depth")
            file.issues.append(BlockquoteIssue(
                line=lineno, kind="depth_jump", message=message))
        current.last_depth = depth
        if missing_space:
            file.issues.append(BlockquoteIssue(
                line=lineno, kind="missing_space",
                message="blockquote marker '>' runs into its "
                        "text; write '> text' so the quote is "
                        "easy to see"))
        if content:
            _add_content(file, current, lineno, depth, content)
            lazy_ok = True
        else:
            lazy_ok = False

    close()
    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def _add_content(file: BlockquotesFile, current: _QuoteBuilder,
                 lineno: int, depth: int, content: str) -> None:
    """Add one content line to the open quote, checking alerts."""
    match = _ALERT_RE.match(content)
    if match:
        written = match.group("type")
        rest = match.group("rest").strip()
        first = lineno == current.start_line
        if written in ALERT_TYPES and first and depth == 1 \
                and not rest:
            current.alert = written
            current.seen_text = True
            return  # the marker is not quote text
        if written in ALERT_TYPES:
            file.issues.append(BlockquoteIssue(
                line=lineno, kind="misplaced_alert",
                message=f"'[!{written}]' alert marker must be "
                        "alone on the first line of the "
                        "blockquote at depth 1, or GitHub "
                        "renders it as plain text"))
        elif written.upper() in ALERT_TYPES:
            file.issues.append(BlockquoteIssue(
                line=lineno, kind="unknown_alert",
                message=f"'[!{written}]' is not a recognised "
                        f"alert; write '[!{written.upper()}]' "
                        "alone on the first quoted line"))
        else:
            file.issues.append(BlockquoteIssue(
                line=lineno, kind="unknown_alert",
                message=f"'[!{written}]' is not a GitHub alert; "
                        "use one of "
                        + ", ".join(f"[!{kind}]"
                                    for kind in ALERT_TYPES)
                        + " alone on the first quoted line"))
    current.seen_text = True
    plain = _plain_text(content)
    if plain:
        current.texts.append(plain)


def _blockquotes_file(path: Path, label: str) -> BlockquotesFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return BlockquotesFile(path=label,
                               error=f"could not read: {exc}")
    file = check_blockquotes(text, source=label)
    file.path = label
    return file


def build_blockquotes(path: str | Path) -> BlockquotesReport:
    """Check blockquotes in the file, skill, or library at *path*.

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
        return BlockquotesReport(
            path=str(path), kind="file",
            files=[_blockquotes_file(root, root.name)])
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
    return BlockquotesReport(
        path=str(path), kind=kind,
        files=[_blockquotes_file(candidate,
                                 candidate.relative_to(root)
                                 .as_posix())
               for candidate in candidates])


def render_blockquotes(report: BlockquotesReport) -> str:
    """The report as text: one section per file, each quote with
    its line range, depth, and a preview of its text."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['blockquotes']} blockquote(s), "
             f"{summary['quoted_lines']} quoted line(s), "
             f"{summary['nested']} nested, "
             f"{summary['alerts']} alert(s), "
             f"{summary['empty']} empty, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    flags = {"empty_blockquote": "[empty]",
             "depth_jump": "[depth jump]",
             "missing_space": "[missing space]",
             "unknown_alert": "[unknown alert]",
             "misplaced_alert": "[misplaced alert]"}
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.blockquotes)} "
                     f"blockquote(s), {len(file.issues)} issue(s)")
        if not file.blockquotes:
            lines.append("  (no blockquotes)")
        for quote in file.blockquotes:
            preview = quote.text
            if len(preview) > 80:
                preview = preview[:77].rstrip() + "..."
            line = (f"  lines {quote.start_line}-{quote.end_line} "
                    f"depth {quote.depth} {preview!r}")
            if quote.alert:
                line += f" [alert: {quote.alert}]"
            seen = []
            for issue in file.issues:
                if quote.start_line <= issue.line <= quote.end_line \
                        and flags[issue.kind] not in seen:
                    seen.append(flags[issue.kind])
            for flag in seen:
                line += f" {flag}"
            lines.append(line)
        for issue in file.issues:
            lines.append(f"  issue line {issue.line}: "
                         f"{issue.message}")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: BlockquotesReport,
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


def write_blockquotes(report: BlockquotesReport,
                      output: str | Path, *,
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
            else render_blockquotes(report))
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
