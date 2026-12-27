"""Inventory and check every Markdown link in a file, skill, or library.

``anchors`` is the close look at fragment links alone and
``images`` at pictures alone; ``links`` is the whole inventory —
every link (and image reference) in every Markdown file under a
skill folder or a library directory, or in one single Markdown
file, classified by where it points::

    skills/alpha (skill): 2 file(s), 5 link(s), 2 relative, 1 external, 1 anchor-only, 0 mailto, 0 other-scheme, 1 broken, 1 issue(s), 0 error(s)
    SKILL.md — 3 link(s), 1 reference definition(s), 1 issue(s)
      line 9: [guide](guide.md) — relative, ok
      line 11: [gone](nope.md) — relative, MISS broken
        issue line 11: relative link target does not exist: nope.md
      line 13: <https://example.com> — external, ok
      reference [g]: guide.md (line 20, 1 use(s))

Four spellings are inventoried: inline (``[text](target)``,
including the ``<target with spaces>`` form and titles),
reference style (``[text][label]``, collapsed ``[text][]``, and
shortcut ``[text]`` when a ``[label]: target`` definition exists
in the same file; the first definition of a label wins, as in
CommonMark, and every definition is inventoried with its use
count), autolinks (``<https://…>``, ``<mailto:…>``, and bare
email autolinks ``<name@example.com>``), and HTML
``<a href="…">``. Image references (``![alt](src)`` and friends,
including a badge image nested in a link) are inventoried too,
marked ``image``, as they always have been; ``images`` remains
the close look at alt text and image files.

Each link is classified ``relative`` (an internal relative path),
``external`` (``http(s)://`` or protocol-relative ``//host``),
``anchor`` (a ``#fragment`` in the same file), ``mailto``, or
``other_scheme`` (``tel:``, ``ftp:``, …), plus ``absolute`` for
site-root ``/path``, drive-letter, and ``file:`` targets, and
``empty``/``unresolved`` for the two spellings that point
nowhere. External and other-scheme links are listed, never
fetched (no network, ever); a site-root absolute path is listed
unchecked, because no site root is known here. A relative target
is resolved against the folder of the Markdown file that links
to it, with any ``#fragment`` and ``?query`` stripped and the
path URL-decoded, and must exist on disk (file or folder). A
fragment on a same-file or relative Markdown target is checked
against that file's headings and explicit HTML anchors with
GitHub slug rules, exactly as in ``anchors``.

Defects are reported as issues with line numbers instead of
being dropped: a relative target that does not exist
(``broken_relative``), an empty destination
(``empty_destination``), a bare ``#`` or trailing ``#`` with no
fragment (``empty_anchor``), a fragment matching no heading
(``broken_anchor``), a reference with no definition
(``unresolved_reference``), a duplicate reference definition,
a target reached through a symlink (never followed), an
unreadable Markdown fragment target, and an ``http(s)://``
target with no host. Frontmatter, fenced code blocks, inline
code spans, and HTML comments are skipped — a link shown as an
example is not a link — an escaped ``\\[`` is literal text, and
footnote references are not links. ``--strict`` turns any issue
into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with ``anchors``/
``images``; every Markdown file under it is scanned), or a
single ``.md``/``.markdown`` file. Symlinks are never followed
— a symlinked ``PATH``, file, or folder is refused or skipped —
and caches (``__pycache__``, ``.git``, ``.pytest_cache``) are
excluded. A file that cannot be read as UTF-8 is reported as
an error on that file and never stops the rest; a missing path,
a non-Markdown file, or a library with no skill folders is an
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
from urllib.parse import unquote, urlsplit

from .anchors import _parse_a_tag, extract_anchors
from .core import SkillpackError
from .images import (_REF_DEF_RE, _TITLE_ONLY_RE, _mask_code_spans,
                     _mask_comments, _normalise_label, _parse_bracket,
                     _parse_inline_destination, _visible_lines)
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .validate import SKILL_FILENAME

_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")
_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_AUTOLINK_SCHEME_RE = re.compile(
    r"^[A-Za-z][A-Za-z0-9+.-]{1,31}:[^\s<>]*$")
_AUTOLINK_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
_ESCAPED_PUNCT_RE = re.compile(r"\\([!\"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~])")


@dataclass
class LinkIssue:
    """One defect in a link: what, and on which line."""

    line: int  # 1-based
    kind: str  # broken_relative | empty_destination | empty_anchor |
    #            broken_anchor | unresolved_reference |
    #            duplicate_reference | symlinked_target |
    #            unreadable_target | invalid_target
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class LinkReference:
    """One ``[label]: target`` definition and how often it is used."""

    label: str
    target: str
    title: str | None = None
    line: int = 0  # 1-based
    uses: int = 0
    duplicate: bool = False  # a later definition; the first wins

    def to_dict(self) -> dict:
        return {"label": self.label, "target": self.target,
                "title": self.title, "line": self.line,
                "uses": self.uses, "duplicate": self.duplicate}


@dataclass
class LinkEntry:
    """One inventoried link (or image reference) and its verdict."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based
    text: str  # link text (alt text for an image)
    target: str  # as written (reference style: the resolved target)
    kind: str = "internal"  # legacy verdict: internal | broken |
    #            anchor | broken-anchor | external
    image: bool = False
    column: int = 1  # 1-based, in characters
    category: str = "relative"  # relative | external | anchor |
    #            mailto | other_scheme | absolute | empty |
    #            unresolved
    style: str = "inline"  # inline | reference | autolink | html
    reference: str | None = None  # label used, reference style only
    title: str | None = None
    scheme: str | None = None  # lowercased, when the target has one
    exists: bool | None = None  # relative/absolute only; None unchecked
    status: str = "ok"  # ok | broken | broken_anchor | empty |
    #            unresolved | symlinked | unreadable_target |
    #            unchecked (bare text, or a site-root path)
    issues: list[LinkIssue] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "column": self.column,
            "text": self.text,
            "target": self.target,
            "kind": self.kind,
            "category": self.category,
            "style": self.style,
            "reference": self.reference,
            "title": self.title,
            "scheme": self.scheme,
            "image": self.image,
            "exists": self.exists,
            "status": self.status,
            "issues": [issue.to_dict() for issue in self.issues],
        }


@dataclass
class LinksFile:
    """One Markdown file's links, definitions, and issues."""

    path: str  # root-relative POSIX path; the file name for one file
    links: list[LinkEntry] = field(default_factory=list)
    references: list[LinkReference] = field(default_factory=list)
    issues: list[LinkIssue] = field(default_factory=list)
    # file-level issues (duplicate reference definitions)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "links": [link.to_dict() for link in self.links],
            "references": [ref.to_dict() for ref in self.references],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class LinksReport:
    """Links of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[LinksFile] = field(default_factory=list)

    @property
    def links(self) -> list[LinkEntry]:
        return [link for file in self.files for link in file.links]

    @property
    def issues(self) -> list[LinkIssue]:
        return ([issue for link in self.links for issue in link.issues]
                + [issue for file in self.files
                   for issue in file.issues])

    @property
    def any_issues(self) -> bool:
        return any(link.issues for link in self.links) or \
            any(file.issues for file in self.files)

    @property
    def any_broken(self) -> bool:
        return any(link.status in ("broken", "broken_anchor")
                   for link in self.links)

    @property
    def summary(self) -> dict:
        links = self.links
        summary = {
            "files": len(self.files),
            "files_with_links": sum(1 for file in self.files
                                    if file.links),
            "total": len(links),
            "links": len(links),
            # Legacy verdict counts, kept for existing consumers.
            "internal": 0, "broken": 0, "anchor": 0,
            "broken-anchor": 0, "external": 0,
            # Category counts.
            "relative": 0, "external_http": 0, "anchor_only": 0,
            "mailto": 0, "other_scheme": 0, "absolute": 0,
            "empty": 0, "unresolved": 0,
            # Style counts.
            "inline": 0, "reference": 0, "autolink": 0, "html": 0,
            "images": sum(1 for link in links if link.image),
            "unique_targets": len({link.target for link in links
                                   if link.target}),
            "reference_definitions": sum(
                len(file.references) for file in self.files),
            "unused_references": sum(
                1 for file in self.files for ref in file.references
                if not ref.uses and not ref.duplicate),
            "files_with_issues": sum(
                1 for file in self.files
                if file.issues
                or any(link.issues for link in file.links)),
            "issues": len(self.issues),
            "errors": sum(1 for file in self.files if file.error),
        }
        category_keys = {"relative": "relative",
                         "external": "external_http",
                         "anchor": "anchor_only",
                         "mailto": "mailto",
                         "other_scheme": "other_scheme",
                         "absolute": "absolute",
                         "empty": "empty",
                         "unresolved": "unresolved"}
        for link in links:
            summary[link.kind] += 1
            summary[category_keys[link.category]] += 1
            summary[link.style] += 1
        return summary

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "summary": self.summary,
            "files": [file.to_dict() for file in self.files],
            # Flat inventory, kept for existing consumers.
            "links": [link.to_dict() for link in self.links],
        }


def _legacy_kind(link: LinkEntry) -> str:
    """The pre-0.49 verdict word for one classified link."""
    if link.category in ("external", "mailto", "other_scheme"):
        return "external"
    if link.category == "anchor":
        return "anchor" if link.status in ("ok", "unchecked") \
            else "broken-anchor"
    if link.status == "broken_anchor" or \
            (link.status == "empty" and link.category == "relative"):
        return "broken-anchor"
    if link.status in ("ok", "unchecked"):
        # A relative target carrying a fragment was an "anchor"
        # verdict before 0.49.0; keep that word for consumers.
        if link.category == "relative" and "#" in link.target:
            return "anchor"
        return "internal"
    return "broken"


def _issue(link: LinkEntry, kind: str, message: str) -> None:
    link.issues.append(LinkIssue(line=link.line, kind=kind,
                                 message=message))


def _symlink_component(base: Path, relative: Path) -> bool:
    """True when reaching *relative* from *base* crosses a symlink."""
    current = base
    for part in relative.parts:
        if part in ("", "."):
            continue
        current = current / part
        if current.is_symlink():
            return True
    return False


def _anchor_names_of(path: Path,
                     cache: dict[str, set[str] | None]
                     ) -> set[str] | None:
    """Heading/explicit anchors of a Markdown file, None unreadable."""
    key = os.path.normpath(os.path.abspath(path))
    if key not in cache:
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            cache[key] = None
        else:
            cache[key] = extract_anchors(text).anchor_names
    return cache[key]


def _check_fragment(link: LinkEntry, fragment: str,
                    names: set[str] | None, where: str) -> None:
    if names is None:
        link.status = "unreadable_target"
        _issue(link, "unreadable_target",
               f"link target {where} could not be read as UTF-8, "
               f"so fragment #{fragment} was not checked")
    elif fragment in names:
        link.status = "ok"
    else:
        link.status = "broken_anchor"
        _issue(link, "broken_anchor",
               f"anchor #{fragment} matches no heading in {where}")


def _check_local(link: LinkEntry, candidate: Path, *,
                 fragment: str, has_fragment: bool,
                 cache: dict[str, set[str] | None]) -> None:
    """Existence (and Markdown fragment) check for a local target."""
    if not os.path.lexists(candidate):
        link.exists = False
        link.status = "broken"
        _issue(link, "broken_relative",
               f"relative link target does not exist: {link.target}")
        return
    link.exists = True
    if not has_fragment:
        link.status = "ok"
        return
    if not fragment:
        link.status = "empty"
        _issue(link, "empty_anchor",
               f"link [{link.text}]({link.target}) has an empty "
               "fragment; it lands at the top of the target, "
               "not on a heading")
        return
    if candidate.is_file() and \
            candidate.suffix.lower() in _MARKDOWN_SUFFIXES:
        _check_fragment(link, fragment,
                        _anchor_names_of(candidate, cache),
                        candidate.name)
    else:
        # A fragment on a folder or a non-Markdown file (a PDF
        # page, say) is not a heading anchor; nothing to check.
        link.status = "ok"


def _classify(link: LinkEntry, base_dir: Path | None,
              own_anchors, cache: dict[str, set[str] | None],
              *, unresolved: bool = False) -> None:
    """Fill category/kind/status/exists and defect issues."""
    target = _ESCAPED_PUNCT_RE.sub(r"\1", link.target.strip())
    link.target = target
    if unresolved:
        link.category = "unresolved"
        link.status = "unresolved"
        _issue(link, "unresolved_reference",
               f"reference [{link.reference}] has no definition "
               "in this file")
        link.kind = _legacy_kind(link)
        return
    if not target:
        link.category = "empty"
        link.status = "empty"
        _issue(link, "empty_destination",
               f"link [{link.text}] has an empty destination")
        link.kind = _legacy_kind(link)
        return
    if target.startswith("//"):
        link.category = "external"
        link.status = "ok"
        link.kind = _legacy_kind(link)
        return
    if _DRIVE_RE.match(target):
        link.category = "absolute"
        if base_dir is None:
            link.status = "unchecked"
        else:
            _check_local(link, Path(target), fragment="",
                         has_fragment=False, cache=cache)
        link.kind = _legacy_kind(link)
        return
    scheme_match = _SCHEME_RE.match(target)
    if scheme_match:
        scheme = scheme_match.group(1).lower()
        link.scheme = scheme
        rest = target[scheme_match.end():]
        if scheme in ("http", "https"):
            link.category = "external"
            if urlsplit(target).netloc:
                link.status = "ok"
            else:
                link.status = "broken"
                _issue(link, "invalid_target",
                       f"external link has no host: {target}")
        elif scheme == "mailto":
            link.category = "mailto"
            if rest.split("?", 1)[0]:
                link.status = "ok"
            else:
                link.status = "empty"
                _issue(link, "empty_destination",
                       "mailto link has no address")
        elif scheme == "file":
            split = urlsplit(target)
            if split.netloc and split.netloc.lower() != "localhost":
                link.category = "other_scheme"
                link.status = "ok"
            else:
                link.category = "absolute"
                if base_dir is None:
                    link.status = "unchecked"
                else:
                    _check_local(
                        link, Path(unquote(split.path)),
                        fragment=unquote(split.fragment),
                        has_fragment="#" in target, cache=cache)
        else:
            link.category = "other_scheme"
            if rest:
                link.status = "ok"
            else:
                link.status = "empty"
                _issue(link, "empty_destination",
                       f"{scheme}: link has nothing after the scheme")
        link.kind = _legacy_kind(link)
        return
    split = urlsplit(target)
    path_part = unquote(split.path)
    fragment = unquote(split.fragment)
    has_fragment = "#" in target
    if target.startswith("#"):
        link.category = "anchor"
        if not fragment:
            link.status = "empty"
            _issue(link, "empty_anchor",
                   f"link [{link.text}](#) has an empty fragment; "
                   "it lands at the top of the page, "
                   "not on a heading")
        else:
            _check_fragment(link, fragment, own_anchors(),
                            link.source or "this file")
        link.kind = _legacy_kind(link)
        return
    if path_part.startswith("/"):
        # Site-root absolute: listed, never checked against the
        # local filesystem root — no site root is known here.
        link.category = "absolute"
        link.status = "unchecked"
        link.kind = _legacy_kind(link)
        return
    link.category = "relative"
    if not path_part:
        # A query-only target (?page=2) is this same document.
        link.exists = True if base_dir is not None else None
        link.status = "ok" if base_dir is not None else "unchecked"
        link.kind = _legacy_kind(link)
        return
    if base_dir is None:
        link.status = "unchecked"
        link.kind = _legacy_kind(link)
        return
    relative = Path(path_part)
    if _symlink_component(base_dir, relative):
        link.status = "symlinked"
        _issue(link, "symlinked_target",
               f"link target is reached through a symlink, "
               f"not followed: {target}")
        link.kind = _legacy_kind(link)
        return
    candidate = Path(os.path.normpath(base_dir / relative))
    _check_local(link, candidate, fragment=fragment,
                 has_fragment=has_fragment, cache=cache)
    link.kind = _legacy_kind(link)


def _extract(text: str, *, source: str, base_dir: Path | None,
             cache: dict[str, set[str] | None]) -> LinksFile:
    lines = text.splitlines()
    visible = _mask_comments(_visible_lines(lines))
    file = LinksFile(path=source)

    own: list[set[str]] = []

    def own_anchors() -> set[str]:
        if not own:
            own.append(extract_anchors(text).anchor_names)
        return own[0]

    # Reference definitions first: they may follow their uses.
    definitions: dict[str, LinkReference] = {}
    definition_lines: set[int] = set()
    index = 0
    while index < len(lines):
        line = visible[index]
        match = _REF_DEF_RE.match(line) if line is not None else None
        if not match or match.group(1).startswith("^"):
            index += 1
            continue
        def_index = index
        label = match.group(1)
        target = match.group(2) if match.group(2) is not None \
            else match.group(3)
        title = next((group for group in match.groups()[3:]
                      if group is not None), None)
        definition_lines.add(index)
        if title is None and index + 1 < len(lines) \
                and visible[index + 1] is not None:
            title_match = _TITLE_ONLY_RE.match(visible[index + 1])
            if title_match:
                title = next(group for group in title_match.groups()
                             if group is not None)
                definition_lines.add(index + 1)
                index += 1
        if target is None:
            index += 1
            continue  # "[label]:" alone defines nothing
        reference = LinkReference(label=label, target=target,
                                  title=title, line=def_index + 1)
        key = _normalise_label(label)
        if key in definitions:
            reference.duplicate = True
            file.issues.append(LinkIssue(
                line=def_index + 1, kind="duplicate_reference",
                message=f"reference [{label}] is defined again; "
                        "the first definition wins"))
        else:
            definitions[key] = reference
        file.references.append(reference)
        index += 1

    def add(line_index: int, column: int, text_: str, target: str,
            style: str, *, reference: str | None = None,
            title: str | None = None, image: bool = False,
            unresolved: bool = False) -> None:
        link = LinkEntry(source=source, line=line_index + 1,
                         text=text_, target=target, image=image,
                         column=column, style=style,
                         reference=reference, title=title)
        _classify(link, base_dir, own_anchors, cache,
                  unresolved=unresolved)
        file.links.append(link)

    def add_reference(line_index: int, column: int, text_: str,
                      label: str, *, image: bool = False) -> None:
        definition = definitions.get(_normalise_label(label))
        if definition is None:
            add(line_index, column, text_, "", "reference",
                reference=label, image=image, unresolved=True)
        else:
            definition.uses += 1
            add(line_index, column, text_, definition.target,
                "reference", reference=label,
                title=definition.title, image=image)

    def add_nested_images(line_index: int, column: int,
                          text_: str) -> None:
        """A badge image inside link text is inventoried too."""
        position = 0
        while position < len(text_):
            if not text_.startswith("![", position):
                position += 1
                continue
            start = position
            bracket = _parse_bracket(text_, position + 1)
            if bracket is None:
                position += 2
                continue
            alt, after = bracket
            if after < len(text_) and text_[after] == "(":
                parsed = _parse_inline_destination(text_, after)
                if parsed is not None:
                    target, title, position = parsed
                    add(line_index, column + 1 + start,
                        alt, target, "inline", title=title,
                        image=True)
                    continue
            elif after < len(text_) and text_[after] == "[":
                label_bracket = _parse_bracket(text_, after)
                if label_bracket is not None:
                    label, position = label_bracket
                    add_reference(line_index, column + 1 + start, alt,
                                  label if label.strip() else alt,
                                  image=True)
                    continue
            position = after

    for line_index, raw in enumerate(visible):
        if raw is None or line_index in definition_lines:
            continue
        line = _mask_code_spans(raw)
        position = 0
        while position < len(line):
            if line[position] == "\\" and position + 1 < len(line):
                position += 2
                continue
            if line.startswith("![", position):
                bracket = _parse_bracket(line, position + 1)
                if bracket is None:
                    position += 2
                    continue
                alt, after = bracket
                if after < len(line) and line[after] == "(":
                    parsed = _parse_inline_destination(line, after)
                    if parsed is None:
                        position = after
                        continue
                    target, title, end = parsed
                    add(line_index, position + 1, alt, target,
                        "inline", title=title, image=True)
                    position = end
                    continue
                if after < len(line) and line[after] == "[":
                    label_bracket = _parse_bracket(line, after)
                    if label_bracket is not None:
                        label, end = label_bracket
                        add_reference(
                            line_index, position + 1, alt,
                            label if label.strip() else alt,
                            image=True)
                        position = end
                        continue
                if _normalise_label(alt) in definitions:
                    add_reference(line_index, position + 1, alt, alt,
                                  image=True)
                position = after
                continue
            if line[position] == "[":
                bracket = _parse_bracket(line, position)
                if bracket is None:
                    position += 1
                    continue
                text_, after = bracket
                if text_.startswith("^"):  # footnote reference
                    position = after
                    continue
                if after < len(line) and line[after] == "(":
                    parsed = _parse_inline_destination(line, after)
                    if parsed is None:
                        position = after
                        continue
                    target, title, end = parsed
                    add_nested_images(line_index, position + 1, text_)
                    add(line_index, position + 1, text_, target,
                        "inline", title=title)
                    position = end
                    continue
                if after < len(line) and line[after] == "[":
                    label_bracket = _parse_bracket(line, after)
                    if label_bracket is not None:
                        label, end = label_bracket
                        if label.startswith("^"):  # footnote
                            position = end
                            continue
                        add_nested_images(line_index, position + 1,
                                          text_)
                        add_reference(
                            line_index, position + 1, text_,
                            label if label.strip() else text_)
                        position = end
                        continue
                if _normalise_label(text_) in definitions:
                    add_nested_images(line_index, position + 1, text_)
                    add_reference(line_index, position + 1, text_,
                                  text_)
                position = after
                continue
            if line[position] == "<":
                parsed_tag = _parse_a_tag(line, position) \
                    if line[position + 1:position + 2].lower() == "a" \
                    and (position + 2 >= len(line)
                         or line[position + 2] in " \t/>") else None
                if parsed_tag is not None:
                    attrs, end = parsed_tag
                    if "href" in attrs:
                        add(line_index, position + 1, "",
                            attrs.get("href") or "", "html",
                            title=attrs.get("title"))
                    position = end
                    continue
                close = line.find(">", position + 1)
                if close != -1:
                    inner = line[position + 1:close]
                    if _AUTOLINK_SCHEME_RE.match(inner):
                        add(line_index, position + 1, inner, inner,
                            "autolink")
                        position = close + 1
                        continue
                    if _AUTOLINK_EMAIL_RE.match(inner):
                        add(line_index, position + 1, inner,
                            f"mailto:{inner}", "autolink")
                        position = close + 1
                        continue
                position += 1
                continue
            position += 1

    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file


def extract_links(text: str, *, source: str = "",
                  base_dir: str | Path | None = None) -> LinksFile:
    """The links in one Markdown document's *text*.

    Each link is tagged with *source*. Frontmatter, fenced code,
    code spans, and HTML comments are skipped. Relative targets
    are checked on disk only when *base_dir* (the folder the
    document lives in) is given; without it they are classified
    ``relative`` with ``exists`` left ``None`` and status
    ``unchecked``. Same-file fragments are always checked against
    the document's own headings.
    """
    return _extract(text, source=source,
                    base_dir=Path(base_dir)
                    if base_dir is not None else None,
                    cache={})


def _links_file(path: Path, label: str,
                cache: dict[str, set[str] | None]) -> LinksFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return LinksFile(path=label, error=f"could not read: {exc}")
    file = _extract(text, source=label, base_dir=path.parent,
                    cache=cache)
    file.path = label
    return file


def build_links(path: str | Path) -> LinksReport:
    """Inventory links in the file, skill, or library at *path*.

    Per-file read problems are reported on that file and never
    stop the rest. A missing path, a symlinked path, a file that
    is not Markdown, a directory that is neither a skill nor a
    library with skill folders, or a folder with no readable
    Markdown files (only symlinked ones, say) raises
    :class:`SkillpackError`. Nothing is written; external links
    are never fetched.
    """
    root = Path(path).expanduser()
    if root.is_symlink():
        raise SkillpackError(
            f"refusing to follow a symlink: {path}")
    cache: dict[str, set[str] | None] = {}
    if root.is_file():
        if root.suffix.lower() not in _MARKDOWN_SUFFIXES:
            raise SkillpackError(
                f"not a Markdown file: {path} — pass a .md file, a "
                "skill folder, or a library directory")
        return LinksReport(
            path=str(path), kind="file",
            files=[_links_file(root, root.name, cache)])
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
    return LinksReport(
        path=str(path), kind=kind,
        files=[_links_file(candidate,
                           candidate.relative_to(root).as_posix(),
                           cache)
               for candidate in candidates])


def check_links(path: str | Path = ".") -> LinksReport:
    """Inventory/check links at *path* (the original name)."""
    return build_links(path)


def _render_link(link: LinkEntry) -> str:
    if link.style == "html":
        shown = f'<a href="{link.target}">'
    elif link.style == "autolink":
        shown = f"<{link.text}>"
    elif link.style == "reference":
        bang = "!" if link.image else ""
        shown = f"{bang}[{link.text}][{link.reference or ''}]"
        if link.target:
            shown += f" -> {link.target}"
    else:
        bang = "!" if link.image else ""
        shown = f"{bang}[{link.text}]({link.target}"
        if link.title:
            shown += f' "{link.title}"'
        shown += ")"
    miss = "MISS " if link.status not in ("ok", "unchecked") else ""
    return (f"  line {link.line}: {shown} — "
            f"{link.category}, {miss}{link.status}")


def render_links(report: LinksReport) -> str:
    """The report as text: one section per file, issues inline."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['total']} link(s), "
             f"{summary['relative']} relative, "
             f"{summary['external_http']} external, "
             f"{summary['anchor_only']} anchor-only, "
             f"{summary['mailto']} mailto, "
             f"{summary['other_scheme']} other-scheme, "
             f"{summary['broken']} broken, "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.links)} link(s), "
                     f"{len(file.references)} reference "
                     f"definition(s), "
                     f"{len(file.issues) + sum(len(link.issues) for link in file.links)} "
                     "issue(s)")
        if not file.links:
            lines.append("  (no links)")
        for link in file.links:
            lines.append(_render_link(link))
            lines.extend(
                f"    issue line {issue.line}: {issue.message}"
                for issue in link.issues)
        for ref in file.references:
            line = (f"  reference [{ref.label}]: {ref.target} "
                    f"(line {ref.line}, {ref.uses} use(s))")
            if ref.duplicate:
                line += " [duplicate]"
            lines.append(line)
        lines.extend(
            f"  issue line {issue.line}: {issue.message}"
            for issue in file.issues)
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: LinksReport, destination: Path) -> bool:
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


def write_links(report: LinksReport, output: str | Path, *,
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
            else render_links(report))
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
