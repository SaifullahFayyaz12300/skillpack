"""Inventory Markdown autolinks and check their health.

``links`` inventories every link, but an autolink is the one
spelling a writer types from memory — ``<https://…>``,
``<name@example.com>`` — and one slip (a missing scheme, a
space, a forgotten ``>``) leaves it standing as literal
angle brackets for every reader, while a bare
``https://…`` or ``name@example.com`` in prose only becomes
a link in some renderers and plain text in others.
``autolinks`` is that close look, over every Markdown file
under a skill folder or a library directory (or one single
Markdown file)::

    skills/alpha (skill): 2 file(s), 5 autolink(s), 2 uri, 1 email, 1 bare-url, 1 bare-email, 0 empty, 3 issue(s), 0 error(s)
    SKILL.md — 5 autolink(s), 3 issue(s)
      line 9 '<https://example.com>' [uri]
      line 11 '<name@example.com>' [email]
      line 13 'https://example.com' [bare-url]
      issue line 13 [bare url]: bare URL 'https://example.com' is not a link in every renderer; write '<https://example.com>' or '[text](https://example.com)'

Each entry is listed with its line, column, text as
written, kind (``uri``, ``email``, ``bare-url``,
``bare-email``, or ``empty``), the target it points at, and
whether it is a well-formed autolink spelling. Defects are
issues with line numbers: an empty pair of brackets
(``empty_autolink`` — ``<>``), a malformed angle autolink
(``malformed_autolink`` — a missing scheme
``<example.com>`` or ``<www.example.com>``, a space inside
``<https://example.com/a b>``, a missing closing bracket
``<https://example.com``, an empty address after the
scheme ``<https:>``, ``<https://>``), an invalid email
autolink (``invalid_email_autolink`` — ``<name@example>``
with no dot in the domain, ``<name@>``, ``<@example.com>``,
``<na..me@example.com>``, ``<name@-example.com>``, a space
around the ``@``, or ``<mailto:not-an-email>``), a bare URL
in prose (``bare_url`` — ``https://example.com``,
``www.example.com``, ``mailto:name@example.com``), and a
bare email address in prose (``bare_email`` —
``name@example.com``), each with the portable spelling to
write instead. Bare entries are issues for the same reason
a bare ampersand is in ``entities``: some renderers link
them, some leave them as text, so the angle brackets are
the spelling that travels.

Ordinary angle brackets stay clean: a template placeholder
(``<character name>``, ``<age, build, hair>``,
``<file/path>``), a comparison (``a < b``, ``<3s``), a
generic (``List<String>``), an HTML tag and its attributes
(``<a href="https://…">``), and a lone ``<`` are not
autolinks. Only angle brackets whose contents look like an
attempted address — a scheme, ``://``, ``www.``, a
domain, or an ``@`` — are judged. A bare domain with no
``www.`` (``example.com``) is left alone: it is as often a
file name as an address. Existing proper links are never
flagged: inline links and images (text and destination),
reference links and reference definitions, and a shortcut
reference whose text is the address itself are skipped
whole. Frontmatter, fenced code blocks, inline code, HTML
comments, and backslash-escaped brackets or ``@`` signs
are skipped, while a comment shown as inline code stays
text. ``--strict`` turns any issue into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with
``strikethrough``/``entities``; every Markdown file under
it is scanned), or a single ``.md``/``.markdown`` file.
Autolinks are checked per file: nothing carries across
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
from .strikethrough import _blank, _mask_comments_outside_code
from .validate import SKILL_FILENAME

#: Autolink kinds, as named on each entry.
AUTOLINK_KINDS = ("uri", "email", "bare-url", "bare-email",
                  "empty")

# A well-formed email address, as ``links`` reads one: the
# domain must contain a dot, and no label may start or end
# with a hyphen.
_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
# CommonMark scheme: 2-32 characters, then a colon.
_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]{1,31}):(.*)$",
                        re.DOTALL)
_DOMAIN_RE = re.compile(
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+"
    r"[A-Za-z]{2,}$")
# Places where an address is already a proper link, blanked
# before scanning so neither its text nor its destination is
# flagged: inline links/images, reference links, a shortcut
# reference whose text is the address, reference definitions
# (not footnote definitions, whose text is prose), and HTML
# tags with their attributes. A tag name must be followed by
# space, ``/``, or ``>``, so ``<https://…>`` and
# ``<name@example.com>`` are never read as tags.
_PROTECT_RES = (
    re.compile(r"\\<[^>\n]*>"),
    re.compile(r"(?m)^ {0,3}\[(?!\^)[^\]\n]+\]:.*$"),
    re.compile(r"!?\[(?:[^\[\]\\]|\\.|\[[^\]\n]*\])*\]"
               r"\([^)\n]*\)"),
    re.compile(r"!?\[(?:[^\[\]\\]|\\.)*\]\[[^\]\n]*\]"),
    re.compile(r"\[(?:[A-Za-z][A-Za-z0-9+.-]{1,31}:[^\]\s]+"
               r"|www\.[^\]\s]+"
               r"|[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
               r"[A-Za-z0-9.-]+\.[A-Za-z]{2,})\]"),
    re.compile(r"<![^>\n]*>"),
    re.compile(r"<\?[^>\n]*\?>"),
)
_TAG_RE = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*"
                     r"(?:\s[^>\n]*)?/?>")
_BARE_URL_RE = re.compile(
    r"(?<![A-Za-z0-9_@./-])"
    r"(?:[A-Za-z][A-Za-z0-9+.-]{1,31}://"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*"
    r"(?::[0-9]+)?"
    r"|www\.(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+"
    r"[A-Za-z]{2,}(?::[0-9]+)?"
    r"|mailto:[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+)"
    r"(?:[/?#][^\s<>\[\]{}|\"']*)?")
_BARE_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9.!#$%&'*+/=?^_`{|}~@/-])"
    r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+")
_TRAILING = ".,;:!?'\""


@dataclass
class AutolinkIssue:
    """One defect in the autolinks: what, and where."""

    line: int  # 1-based
    kind: str  # empty_autolink | malformed_autolink
    #            | invalid_email_autolink
    #            | bare_url | bare_email
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class Autolink:
    """One Markdown autolink (or bare address) in a file."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based
    column: int  # 1-based
    text: str  # as written, angle brackets included
    kind: str  # uri | email | bare-url | bare-email | empty
    target: str  # where it points (mailto: added for email)
    valid: bool  # a well-formed autolink spelling

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "column": self.column,
            "text": self.text,
            "kind": self.kind,
            "target": self.target,
            "valid": self.valid,
        }


@dataclass
class AutolinksFile:
    """One Markdown file's autolinks and issues."""

    path: str  # root-relative POSIX path; the file name for one file
    autolinks: list[Autolink] = field(default_factory=list)
    issues: list[AutolinkIssue] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "autolinks": [link.to_dict()
                          for link in self.autolinks],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class AutolinksReport:
    """Autolinks of one file, one skill, or a library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[AutolinksFile] = field(default_factory=list)

    @property
    def autolinks(self) -> list[Autolink]:
        return [link for file in self.files
                for link in file.autolinks]

    @property
    def issues(self) -> list[AutolinkIssue]:
        return [issue for file in self.files
                for issue in file.issues]

    @property
    def any_issues(self) -> bool:
        return any(file.issues for file in self.files)

    @property
    def summary(self) -> dict:
        links = self.autolinks
        return {
            "files": len(self.files),
            "autolinks": len(links),
            "uri": sum(1 for link in links
                       if link.kind == "uri"),
            "email": sum(1 for link in links
                         if link.kind == "email"),
            "bare_urls": sum(1 for link in links
                             if link.kind == "bare-url"),
            "bare_emails": sum(1 for link in links
                               if link.kind == "bare-email"),
            "empty": sum(1 for link in links
                         if link.kind == "empty"),
            "valid": sum(1 for link in links if link.valid),
            "malformed": sum(
                1 for issue in self.issues
                if issue.kind == "malformed_autolink"),
            "invalid_emails": sum(
                1 for issue in self.issues
                if issue.kind == "invalid_email_autolink"),
            "files_without_autolinks": sum(
                1 for file in self.files
                if not file.autolinks and not file.error),
            "files_with_issues": sum(
                1 for file in self.files if file.issues),
            "issues": sum(len(file.issues)
                          for file in self.files),
            "errors": sum(1 for file in self.files if file.error),
        }

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "summary": self.summary,
            "files": [file.to_dict() for file in self.files],
        }


def _shown(text: str) -> str:
    """*text* as shown in a message, capped when huge."""
    if len(text) > 60:
        return text[:57] + "…"
    return text


def _valid_email(address: str) -> bool:
    """True for an address a renderer links, dots and all."""
    if not _EMAIL_RE.match(address):
        return False
    local, domain = address.split("@", 1)
    # The pattern alone lets ``na..me@``, ``.name@``, and a
    # numeric top-level domain (``pkg@1.2.3``) through; no
    # mail system accepts any of them.
    top = domain.rsplit(".", 1)[-1]
    return not (local.startswith(".") or local.endswith(".")
                or ".." in local) \
        and top.isalpha() and len(top) >= 2


def _domain_of(text: str) -> bool:
    """True when *text* starts with a domain-like host."""
    host = re.split(r"[/?#:]", text, maxsplit=1)[0]
    return bool(_DOMAIN_RE.match(host))


def _attempted(inner: str) -> bool:
    """True when angle-bracket contents look like an address.

    A placeholder (``<character name>``), a comparison, and a
    generic stay clean; a scheme, ``://``, ``www.``, a
    domain, or an ``@`` with a dot after it is an attempted
    autolink and is judged.
    """
    text = inner.strip()
    if not text:
        return True
    first = text.split()[0]
    lowered = first.lower()
    if "://" in text or lowered.startswith(("www.", "//")):
        return True
    scheme = _SCHEME_RE.match(first)
    if scheme and (scheme.group(2) or scheme.group(1).lower()
                   in ("mailto", "tel", "https", "http",
                       "ftp", "ftps", "file", "ssh", "git")):
        # ``<doi:10.1000/xyz>`` and ``<tel:+1-555>`` are
        # autolinks too; ``<note: see below>`` is not,
        # because nothing follows its colon on the token.
        return True
    if "@" in text:
        # ``<@handle>`` is a mention placeholder; anything
        # with a local part before the ``@`` is an attempted
        # address, dotted domain or not.
        before, after = text.split("@", 1)
        if not before.strip():
            after = after.strip()
            return "." in after.split()[0] if after else True
        return True
    return _domain_of(first)


def _classify(inner: str) -> tuple[str, str, str | None]:
    """Judge angle-bracket contents.

    Returns (kind, target, issue kind or None) and leaves the
    wording of any issue to the caller, which knows whether
    the closing bracket was even there.
    """
    if not inner.strip():
        return "empty", "", "empty_autolink"
    if any(char.isspace() for char in inner) \
            or "<" in inner:
        kind = "email" if "@" in inner else "uri"
        issue = ("invalid_email_autolink" if "@" in inner
                 and "://" not in inner
                 else "malformed_autolink")
        return kind, inner.strip(), issue
    scheme = _SCHEME_RE.match(inner)
    if scheme and "." in scheme.group(1) \
            and scheme.group(2)[:1].isdigit():
        # ``<example.com:8080/path>`` is a host and port
        # with its scheme missing, not a scheme named
        # ``example.com``.
        return "uri", inner, "malformed_autolink"
    if scheme:
        name, rest = scheme.group(1).lower(), scheme.group(2)
        if name == "mailto":
            address = rest.split("?", 1)[0]
            if _valid_email(address):
                return "uri", inner, None
            return "email", inner, "invalid_email_autolink"
        if not rest or rest in ("//", "/"):
            return "uri", inner, "malformed_autolink"
        if rest.startswith("//") \
                and not _domain_of(rest[2:]) \
                and not re.match(r"[A-Za-z0-9-]+(?::[0-9]+)?"
                                 r"(?:[/?#]|$)", rest[2:]):
            return "uri", inner, "malformed_autolink"
        return "uri", inner, None
    if _valid_email(inner):
        return "email", f"mailto:{inner}", None
    if "@" in inner:
        return "email", inner, "invalid_email_autolink"
    return "uri", inner, "malformed_autolink"


def _angle_message(text: str, inner: str, issue: str,
                   closed: bool) -> str:
    shown = _shown(text)
    if issue == "empty_autolink":
        return (f"empty autolink {shown!r} points nowhere; "
                "give it an address or remove the brackets")
    if not closed:
        return (f"malformed autolink {shown!r} is missing its "
                f"closing '>'; write {_shown(text + '>')!r}")
    if issue == "invalid_email_autolink":
        return (f"invalid email autolink {shown!r} will not "
                "be linked; write a full address with a "
                "dotted domain and no spaces, as in "
                "'<name@example.com>'")
    if any(char.isspace() for char in inner):
        return (f"malformed autolink {shown!r} has a space "
                "inside it (or is missing its closing '>'); "
                "autolinks cannot contain spaces — encode "
                "them as '%20' or use '[text](url)'")
    scheme = _SCHEME_RE.match(inner)
    if scheme and not scheme.group(2).strip("/"):
        return (f"malformed autolink {shown!r} has a scheme "
                "but no address after it; complete it or "
                "remove the brackets")
    if _domain_of(inner) or inner.lower().startswith("www."):
        address = inner if "://" in inner else f"https://{inner}"
        return (f"malformed autolink {shown!r} is missing "
                f"its scheme; write {_shown('<' + address + '>')!r}")
    if inner.startswith("//"):
        return (f"malformed autolink {shown!r} is missing "
                f"its scheme; write "
                f"{_shown('<https:' + inner + '>')!r}")
    return (f"malformed autolink {shown!r} will not be "
            "linked; write a full address with a scheme, as "
            "in '<https://example.com>'")


def _trim_bare(text: str) -> str:
    """A bare address without the sentence punctuation on it."""
    while text and text[-1] in _TRAILING:
        text = text[:-1]
    # A closing bracket that never opened inside the address
    # belongs to the sentence around it.
    for closer, opener in ((")", "("), ("]", "["), ("}", "{")):
        while text.endswith(closer) \
                and text.count(closer) > text.count(opener):
            text = text[:-1]
            while text and text[-1] in _TRAILING:
                text = text[:-1]
    if text.endswith("&amp;"):
        text = text[:-5]
    return text


def check_autolinks(text: str, *,
                    source: str = "") -> AutolinksFile:
    """The autolinks in one Markdown document, checked.

    Each entry is tagged with *source*. Empty, malformed,
    and invalid-email angle autolinks and bare URLs and
    email addresses in prose are issues. Placeholders,
    comparisons, HTML tags, proper links and images,
    reference links and definitions, frontmatter, fenced
    code, inline code, HTML comments, and escaped brackets
    are skipped.
    """
    lines = text.splitlines()
    visible = _visible_lines(lines)
    file = AutolinksFile(path=source)
    base = [line if line is not None else " " * len(lines[index])
            for index, line in enumerate(visible)]
    joined = _mask_comments_outside_code("\n".join(base))
    joined = _blank(joined, _span_ranges(joined))
    for pattern in _PROTECT_RES:
        joined = _blank(
            joined, [match.span()
                     for match in pattern.finditer(joined)])
    # HTML tags, except a tag-shaped attempt at an address
    # (``<name @example.com>`` has no attribute ``=``).
    joined = _blank(joined, [
        match.span() for match in _TAG_RE.finditer(joined)
        if "=" in match.group(0)
        or ("@" not in match.group(0)
            and "://" not in match.group(0))])
    line_starts = []
    offset = 0
    for line in base:
        line_starts.append(offset)
        offset += len(line) + 1

    def locate(position: int) -> tuple[int, int]:
        line = 1
        for number, start in enumerate(line_starts, start=1):
            if start > position:
                break
            line = number
        return line, position - line_starts[line - 1] + 1

    # Angle autolinks first; each judged range is blanked so
    # the address inside is never also counted as bare.
    judged: list[tuple[int, int]] = []
    index = 0
    while index < len(joined):
        if joined[index] != "<" or _escaped(joined, index):
            index += 1
            continue
        line_end = joined.find("\n", index)
        if line_end == -1:
            line_end = len(joined)
        close = joined.find(">", index + 1, line_end)
        if close == -1:
            # No closing bracket on the line: only an
            # address-shaped token right after the ``<``
            # counts, so a placeholder left open over a
            # line break stays clean.
            token_end = index + 1
            while token_end < line_end \
                    and not joined[token_end].isspace() \
                    and joined[token_end] not in "<>\"'":
                token_end += 1
            inner = joined[index + 1:token_end]
            if not inner or not _attempted(inner):
                index += 1
                continue
            kind, target, _issue = _classify(inner)
            if kind == "empty":
                index += 1
                continue
            issue = ("invalid_email_autolink"
                     if kind == "email" and "@" in inner
                     and not _valid_email(
                         inner.split(":", 1)[-1])
                     and "://" not in inner
                     else "malformed_autolink")
            line, column = locate(index)
            written = joined[index:token_end]
            file.autolinks.append(Autolink(
                source=source, line=line, column=column,
                text=written, kind=kind, target=target,
                valid=False))
            file.issues.append(AutolinkIssue(
                line=line, kind=issue,
                message=_angle_message(written, inner, issue,
                                       closed=False)))
            judged.append((index, token_end))
            index = token_end
            continue
        inner = joined[index + 1:close]
        if not _attempted(inner):
            index = close + 1
            continue
        kind, target, issue = _classify(inner)
        line, column = locate(index)
        written = joined[index:close + 1]
        file.autolinks.append(Autolink(
            source=source, line=line, column=column,
            text=written, kind=kind, target=target,
            valid=issue is None))
        if issue:
            file.issues.append(AutolinkIssue(
                line=line, kind=issue,
                message=_angle_message(written, inner, issue,
                                       closed=True)))
        judged.append((index, close + 1))
        index = close + 1
    joined = _blank(joined, judged)

    # Bare addresses in what is left of the prose.
    bare: list[tuple[int, int]] = []
    for match in _BARE_URL_RE.finditer(joined):
        if _escaped(joined, match.start()):
            continue
        written = _trim_bare(match.group(0))
        if not written:
            continue
        end = match.start() + len(written)
        line, column = locate(match.start())
        target = (f"https://{written}"
                  if written.lower().startswith("www.")
                  else written)
        file.autolinks.append(Autolink(
            source=source, line=line, column=column,
            text=written, kind="bare-url", target=target,
            valid=False))
        file.issues.append(AutolinkIssue(
            line=line, kind="bare_url",
            message=f"bare URL {_shown(written)!r} is not a "
                    "link in every renderer; write "
                    f"{_shown('<' + target + '>')!r} or "
                    f"'[text]({target})'"))
        bare.append((match.start(), end))
    joined = _blank(joined, bare)
    for match in _BARE_EMAIL_RE.finditer(joined):
        if _escaped(joined, match.start()):
            continue
        written = _trim_bare(match.group(0))
        # ``git@github.com:owner/repo`` is an SSH address,
        # not prose, and a dotted local part may not end
        # the address either.
        following = joined[match.start() + len(written):
                           match.start() + len(written) + 1]
        if following == ":" or not _valid_email(written):
            continue
        line, column = locate(match.start())
        file.autolinks.append(Autolink(
            source=source, line=line, column=column,
            text=written, kind="bare-email",
            target=f"mailto:{written}", valid=False))
        file.issues.append(AutolinkIssue(
            line=line, kind="bare_email",
            message=f"bare email address {_shown(written)!r} "
                    "is not a link in every renderer; write "
                    f"{_shown('<' + written + '>')!r} or "
                    f"'[text](mailto:{written})'"))

    file.autolinks.sort(key=lambda link: (link.line,
                                          link.column))
    file.issues.sort(key=lambda issue: (issue.line,
                                        issue.kind))
    return file


def _autolinks_file(path: Path, label: str) -> AutolinksFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return AutolinksFile(path=label,
                             error=f"could not read: {exc}")
    file = check_autolinks(text, source=label)
    file.path = label
    return file


def build_autolinks(path: str | Path) -> AutolinksReport:
    """Check autolinks in the file, skill, or library at *path*.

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
        return AutolinksReport(
            path=str(path), kind="file",
            files=[_autolinks_file(root, root.name)])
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
    return AutolinksReport(
        path=str(path), kind=kind,
        files=[_autolinks_file(candidate,
                               candidate.relative_to(root)
                               .as_posix())
               for candidate in candidates])


def render_autolinks(report: AutolinksReport) -> str:
    """The report as text: one section per file, each entry
    with its line, text as written, and kind."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['autolinks']} autolink(s), "
             f"{summary['uri']} uri, "
             f"{summary['email']} email, "
             f"{summary['bare_urls']} bare-url, "
             f"{summary['bare_emails']} bare-email, "
             f"{summary['empty']} empty, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    flags = {"empty_autolink": "[empty]",
             "malformed_autolink": "[malformed]",
             "invalid_email_autolink": "[invalid email]",
             "bare_url": "[bare url]",
             "bare_email": "[bare email]"}
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.autolinks)} "
                     f"autolink(s), {len(file.issues)} issue(s)")
        if not file.autolinks:
            lines.append("  (no autolinks)")
        for link in file.autolinks:
            preview = link.text
            if len(preview) > 80:
                preview = preview[:77].rstrip() + "..."
            line = f"  line {link.line} {preview!r} [{link.kind}]"
            if not link.valid:
                line += " [not linked]"
            lines.append(line)
        for issue in file.issues:
            lines.append(f"  issue line {issue.line} "
                         f"{flags[issue.kind]}: {issue.message}")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: AutolinksReport,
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


def write_autolinks(report: AutolinksReport,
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
            if as_json else render_autolinks(report))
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
