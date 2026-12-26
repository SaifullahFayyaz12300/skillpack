"""Verify internal Markdown anchor links against actual headings.

``links`` inventories every link and image as one list, anchors
included; ``anchors`` is the close look at the fragment links
alone — every ``#heading-slug`` link in every Markdown file under
a skill folder or a library directory (or one single Markdown
file), checked against the headings it is supposed to land on::

    skills/alpha (skill): 2 file(s), 5 heading(s), 3 anchor link(s), 1 broken, 1 duplicate heading(s), 2 issue(s), 0 error(s)
    SKILL.md — 3 heading(s), 2 anchor link(s), 1 issue(s)
      #alpha — 'Alpha' (level 1, line 5)
      #workflow — 'Workflow' (level 2, line 9), 1 reference(s)
      #workflow-1 — 'Workflow' (level 2, line 20) [duplicate]
      SKILL.md:11: [steps](#workflow) — ok
      SKILL.md:13: [setup](#set-up) — broken (did you mean #setup?)
      issue line 20: heading 'Workflow' repeats an earlier heading; its anchor is #workflow-1, not #workflow

Headings are ATX (``#`` … ``######``) plus single-line Setext
(``===``/``---`` underlines), with inline formatting reduced to
plain text. Anchors follow GitHub's slug rules exactly as in
``toc``: lowercase, punctuation stripped (hyphens and underscores
kept), spaces become hyphens, and a heading whose slug repeats an
earlier one is suffixed ``-1``, ``-2``, … in document order,
counting every heading in the file. A repeated slug is also
reported as a duplicate heading, because ``#workflow`` silently
lands on the first twin and a link written for the second one
needs the suffix. A heading of pure punctuation slugs to the
empty string and cannot be linked to at all; that is reported
too. Explicit HTML anchors (``<a id="…">``, ``<a name="…">``, any
tag's ``id``) are inventoried and count as valid targets.

Three link spellings are checked: inline (``[text](#slug)``,
``[text](other.md#slug)``, including the ``<target>`` form and
titles), reference style (``[text][label]``, collapsed
``[text][]``, and shortcut ``[text]`` when a ``[label]: target``
definition exists in the same file; the first definition of a
label wins, as in CommonMark), and HTML ``<a href="#slug">``.
Same-file fragments are checked against that file; a relative
path to another ``.md``/``.markdown`` file (URL-decoded, query
ignored) is checked against that file's headings, whether or not
it is part of the scanned tree. Fragment matching is
case-sensitive, as in a browser — ``#Workflow`` does not land on
``#workflow`` — and a broken fragment carries a did-you-mean
suggestion when a close anchor exists. Each heading counts how
many checked links land on it, so unreferenced sections are
visible in the summary.

Defects are reported as issues with line numbers: a fragment
that matches no heading (``broken_anchor``), a duplicate heading
slug, an unanchorable (empty-slug) heading, a bare ``#`` link
with no fragment, a cross-file link whose target file is missing,
unreadable, or reached through a symlink (never followed), a
reference link with no definition, and a duplicate reference
definition. External links (any scheme, ``//host``), site-root
absolute paths, links to non-Markdown files, image sources, and
footnote references are not anchor links and are ignored.
Frontmatter, fenced code blocks, inline code spans, and HTML
comments are skipped — an anchor shown as an example is not a
link — and an escaped ``\\[`` is literal text. ``--strict``
turns any issue into exit 1 for CI.

``PATH`` is one skill folder (it contains ``SKILL.md``), a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills (as with ``todos``/
``images``; every Markdown file under it is scanned), or a single
``.md``/``.markdown`` file. Symlinks are never followed — a
symlinked ``PATH``, file, or folder is refused or skipped — and
caches (``__pycache__``, ``.git``, ``.pytest_cache``) are
excluded. A file that cannot be read as UTF-8 is reported as an
error on that file and never stops the rest; a missing path, a
non-Markdown file, or a library with no skill folders is an
error for the whole command. Nothing is written unless an output
file is given, and that write is atomic (temporary file in the
same folder, then rename, keeping an existing file's
permissions), refuses a symlinked destination, and refuses to
overwrite any scanned source file — a report must never destroy
the document it checks.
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
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .core import SkillpackError
from .images import (_ATTR_RE, _REF_DEF_RE, _TITLE_ONLY_RE,
                     _mask_code_spans, _mask_comments,
                     _normalise_label, _parse_bracket,
                     _parse_inline_destination, _visible_lines)
from .outline import (_MARKDOWN_SUFFIXES, _NOT_SETEXT_TEXT_RE,
                      _SETEXT_RE, _markdown_files)
from .toc import _HEADING_RE, _plain_text, github_anchor
from .validate import SKILL_FILENAME

_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_A_TAG_RE = re.compile(r"<a(?=[\s/>])", re.IGNORECASE)
_TAG_RE = re.compile(r"<[A-Za-z][^>]*>")
_ANCHOR_ATTR_RE = re.compile(
    r"\b(?:id|name)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s\"'=<>`]+))",
    re.IGNORECASE)


@dataclass
class AnchorIssue:
    """One defect in an anchor or anchor link: what, and where."""

    line: int  # 1-based
    kind: str  # broken_anchor | duplicate_heading |
    #            unanchorable_heading | empty_anchor |
    #            missing_target_file | unreadable_target |
    #            symlinked_target | unresolved_reference |
    #            duplicate_reference
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class AnchorHeading:
    """One heading and the GitHub anchor it can be linked by."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based
    level: int  # 1-6
    text: str  # plain text, inline formatting reduced
    anchor: str  # final slug, duplicate suffix included
    base: str  # slug before any duplicate suffix
    duplicate: bool = False  # base already used by an earlier heading
    references: int = 0  # checked links landing on this heading

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "level": self.level,
            "text": self.text,
            "anchor": self.anchor,
            "base": self.base,
            "duplicate": self.duplicate,
            "references": self.references,
        }


@dataclass
class ExplicitAnchor:
    """An HTML ``id``/``name`` anchor that links may target."""

    name: str
    line: int  # 1-based

    def to_dict(self) -> dict:
        return {"name": self.name, "line": self.line}


@dataclass
class AnchorLink:
    """One internal fragment link and whether it lands anywhere."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based
    column: int  # 1-based, in characters
    text: str  # link text; "" for HTML <a>
    target: str  # as written (reference style: the resolved target)
    fragment: str  # URL-decoded fragment, without the '#'
    target_file: str | None = None  # None: same file
    style: str = "inline"  # "inline" | "reference" | "html"
    reference: str | None = None  # label used, reference style only
    status: str = "unchecked"  # ok | broken | empty | missing_file |
    #            unreadable_target | symlinked_target |
    #            unresolved | unchecked (cross-file, bare text)
    suggestion: str | None = None  # closest real anchor, when broken

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "column": self.column,
            "text": self.text,
            "target": self.target,
            "fragment": self.fragment,
            "target_file": self.target_file,
            "style": self.style,
            "reference": self.reference,
            "status": self.status,
            "suggestion": self.suggestion,
        }


@dataclass
class AnchorsFile:
    """One Markdown file's headings, anchor links, and issues."""

    path: str  # root-relative POSIX path; the file name for one file
    headings: list[AnchorHeading] = field(default_factory=list)
    explicit_anchors: list[ExplicitAnchor] = field(
        default_factory=list)
    links: list[AnchorLink] = field(default_factory=list)
    issues: list[AnchorIssue] = field(default_factory=list)
    error: str | None = None

    @property
    def anchor_names(self) -> set[str]:
        """Every fragment that lands somewhere in this file."""
        return ({heading.anchor for heading in self.headings
                 if heading.anchor}
                | {anchor.name for anchor in self.explicit_anchors})

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "headings": [heading.to_dict()
                         for heading in self.headings],
            "explicit_anchors": [anchor.to_dict()
                                 for anchor in self.explicit_anchors],
            "links": [link.to_dict() for link in self.links],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class AnchorsReport:
    """Anchors of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[AnchorsFile] = field(default_factory=list)

    @property
    def headings(self) -> list[AnchorHeading]:
        return [heading for file in self.files
                for heading in file.headings]

    @property
    def links(self) -> list[AnchorLink]:
        return [link for file in self.files for link in file.links]

    @property
    def issues(self) -> list[AnchorIssue]:
        return [issue for file in self.files
                for issue in file.issues]

    @property
    def any_issues(self) -> bool:
        return any(file.issues for file in self.files)

    @property
    def any_broken(self) -> bool:
        return any(link.status == "broken" for link in self.links)

    @property
    def summary(self) -> dict:
        headings = self.headings
        links = self.links
        summary = {
            "files": len(self.files),
            "headings": len(headings),
            "duplicate_headings": sum(
                1 for heading in headings if heading.duplicate),
            "explicit_anchors": sum(
                len(file.explicit_anchors) for file in self.files),
            "links": len(links),
            "same_file": sum(1 for link in links
                             if link.target_file is None),
            "cross_file": sum(1 for link in links
                              if link.target_file is not None),
            "referenced_headings": sum(
                1 for heading in headings if heading.references),
            "unreferenced_headings": sum(
                1 for heading in headings if not heading.references),
            "files_with_issues": sum(
                1 for file in self.files if file.issues),
            "issues": sum(len(file.issues) for file in self.files),
            "errors": sum(1 for file in self.files if file.error),
        }
        for status in ("ok", "broken", "empty", "missing_file",
                       "unreadable_target", "symlinked_target",
                       "unresolved", "unchecked"):
            summary[status] = sum(1 for link in links
                                  if link.status == status)
        for style in ("inline", "reference", "html"):
            summary[style] = sum(1 for link in links
                                 if link.style == style)
        return summary

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "summary": self.summary,
            "files": [file.to_dict() for file in self.files],
        }


def _headings(visible: list[str | None], source: str
              ) -> tuple[list[AnchorHeading], list[AnchorIssue]]:
    """Every heading in the visible lines, anchors assigned."""
    headings: list[AnchorHeading] = []
    issues: list[AnchorIssue] = []
    used: set[str] = set()
    counts: dict[str, int] = {}

    def add(level: int, raw: str, lineno: int) -> bool:
        text = _plain_text(raw)
        if not text:
            return False
        base = github_anchor(text)
        anchor = base
        suffix = counts.get(base, 0)
        while anchor in used:
            suffix += 1
            anchor = f"{base}-{suffix}"
        counts[base] = suffix
        used.add(anchor)
        duplicate = suffix > 0
        headings.append(AnchorHeading(
            source=source, line=lineno, level=level, text=text,
            anchor=anchor, base=base, duplicate=duplicate))
        if not base:
            issues.append(AnchorIssue(
                line=lineno, kind="unanchorable_heading",
                message=f"heading {text!r} slugs to an empty "
                        "anchor and cannot be linked to"))
        elif duplicate:
            issues.append(AnchorIssue(
                line=lineno, kind="duplicate_heading",
                message=f"heading {text!r} repeats an earlier "
                        f"heading; its anchor is #{anchor}, "
                        f"not #{base}"))
        return True

    index = 0
    while index < len(visible):
        line = visible[index]
        if line is None:
            index += 1
            continue
        match = _HEADING_RE.match(line)
        if match and match.group(2) and match.group(2).strip() \
                and add(len(match.group(1)), match.group(2),
                        index + 1):
            index += 1
            continue
        # Single-line Setext: a plain text line underlined by ===/---.
        if index + 1 < len(visible) and visible[index + 1] is not None \
                and not _NOT_SETEXT_TEXT_RE.match(line):
            underline = _SETEXT_RE.match(visible[index + 1])
            if underline and add(
                    1 if underline.group(1).startswith("=") else 2,
                    line, index + 1):
                index += 2
                continue
        index += 1
    return headings, issues


def _explicit_anchors(visible: list[str | None]
                      ) -> list[ExplicitAnchor]:
    anchors: list[ExplicitAnchor] = []
    seen: set[str] = set()
    for index, raw in enumerate(visible):
        if raw is None:
            continue
        line = _mask_code_spans(raw)
        for tag in _TAG_RE.finditer(line):
            for match in _ANCHOR_ATTR_RE.finditer(tag.group(0)):
                name = html.unescape(next(
                    group for group in match.groups()
                    if group is not None)).strip()
                if name and name not in seen:
                    seen.add(name)
                    anchors.append(ExplicitAnchor(
                        name=name, line=index + 1))
    return anchors


def _split_target(target: str) -> tuple[str, str] | None:
    """(path, fragment) for an internal anchor target, else None.

    External schemes, ``//host``, site-root absolute paths, links
    with no fragment, and links to non-Markdown files are not
    anchor links. The path is URL-decoded with any query dropped;
    the fragment is URL-decoded (``+`` stays a literal plus).
    """
    if _SCHEME_RE.match(target) or target.startswith("//"):
        return None
    split = urlsplit(target)
    if "#" not in target:
        return None
    path = unquote(split.path)
    if path.startswith("/"):
        return None
    if path and Path(path).suffix.lower() not in _MARKDOWN_SUFFIXES:
        return None
    return path, unquote(split.fragment)


def _suggest(fragment: str, names: set[str]) -> str | None:
    """The closest real anchor to a broken *fragment*, if any."""
    folded = {name.casefold(): name for name in names}
    if fragment.casefold() in folded:
        return folded[fragment.casefold()]
    close = difflib.get_close_matches(
        fragment, sorted(names), n=1, cutoff=0.6)
    return close[0] if close else None


def _resolve_same_file(link: AnchorLink, file: AnchorsFile) -> None:
    """Check a same-file (or bare-text) link against *file*."""
    if not link.fragment:
        link.status = "empty"
        file.issues.append(AnchorIssue(
            line=link.line, kind="empty_anchor",
            message=f"link [{link.text}]({link.target}) has an "
                    "empty fragment; it lands at the top of the "
                    "page, not on a heading"))
        return
    if link.fragment in file.anchor_names:
        link.status = "ok"
        for heading in file.headings:
            if heading.anchor == link.fragment:
                heading.references += 1
                break
        return
    link.status = "broken"
    link.suggestion = _suggest(link.fragment, file.anchor_names)
    message = (f"anchor #{link.fragment} matches no heading"
               + (f" in {file.path}" if file.path else ""))
    if link.suggestion:
        message += f" (did you mean #{link.suggestion}?)"
    file.issues.append(AnchorIssue(
        line=link.line, kind="broken_anchor", message=message))


def _parse_a_tag(text: str, start: int
                 ) -> tuple[dict[str, str | None], int] | None:
    """HTML ``<a ...>`` at *start*: (attributes, index past ``>``)."""
    index = start + 2
    quote = ""
    while index < len(text):
        char = text[index]
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == ">":
            break
        index += 1
    if index >= len(text):
        return None
    attrs: dict[str, str | None] = {}
    for match in _ATTR_RE.finditer(text[start + 2:index]):
        name = match.group(1).lower()
        if name in attrs:
            continue
        value = next((group for group in match.groups()[1:]
                      if group is not None), None)
        attrs[name] = html.unescape(value) if value is not None \
            else None
    return attrs, index + 1


def extract_anchors(text: str, *, source: str = "") -> AnchorsFile:
    """The headings and anchor links in one Markdown document.

    Each heading and link is tagged with *source*. Same-file
    fragments are resolved against the document's own headings
    and explicit HTML anchors; cross-file fragments are left
    ``unchecked`` (there is no filesystem behind bare text) for
    :func:`build_anchors` to resolve. Frontmatter, fenced code,
    inline code spans, and HTML comments are skipped.
    """
    lines = text.splitlines()
    visible = _mask_comments(_visible_lines(lines))
    headings, issues = _headings(visible, source)
    file = AnchorsFile(path=source, headings=headings,
                       explicit_anchors=_explicit_anchors(visible),
                       issues=issues)

    # Reference definitions first: they may follow their uses.
    definitions: dict[str, str] = {}
    definition_lines: set[int] = set()
    index = 0
    while index < len(lines):
        line = visible[index]
        match = _REF_DEF_RE.match(line) if line is not None else None
        if not match or match.group(1).startswith("^"):
            index += 1
            continue
        def_index = index
        label = _normalise_label(match.group(1))
        target = match.group(2) if match.group(2) is not None \
            else match.group(3)
        title = next((group for group in match.groups()[3:]
                      if group is not None), None)
        definition_lines.add(index)
        if title is None and index + 1 < len(lines) \
                and visible[index + 1] is not None:
            title_match = _TITLE_ONLY_RE.match(visible[index + 1])
            if title_match:
                definition_lines.add(index + 1)
                index += 1
        if target is None:
            index += 1
            continue  # "[label]:" alone defines nothing
        if label in definitions:
            file.issues.append(AnchorIssue(
                line=def_index + 1, kind="duplicate_reference",
                message=f"reference [{match.group(1)}] is defined "
                        "again; the first definition wins"))
        else:
            definitions[label] = target
        index += 1

    def add_link(line_index: int, column: int, text: str,
                 target: str, style: str,
                 reference: str | None = None) -> None:
        split = _split_target(target)
        if split is None:
            return  # not an internal anchor link
        path, fragment = split
        link = AnchorLink(
            source=source, line=line_index + 1, column=column,
            text=text, target=target, fragment=fragment,
            target_file=path or None, style=style,
            reference=reference)
        file.links.append(link)
        if path:
            if not fragment:
                link.status = "empty"
                file.issues.append(AnchorIssue(
                    line=link.line, kind="empty_anchor",
                    message=f"link [{text}]({target}) has an "
                            "empty fragment; it lands at the top "
                            f"of {path}, not on a heading"))
            # Otherwise cross-file: build_anchors resolves it.
        else:
            _resolve_same_file(link, file)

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
                # An image source is not an anchor link; skip the
                # whole reference so its fragment is not counted.
                bracket = _parse_bracket(line, position + 1)
                if bracket is None:
                    position += 2
                    continue
                _alt, after = bracket
                if after < len(line) and line[after] == "(":
                    parsed = _parse_inline_destination(line, after)
                    position = parsed[2] if parsed else after
                elif after < len(line) and line[after] == "[":
                    label_bracket = _parse_bracket(line, after)
                    position = label_bracket[1] \
                        if label_bracket else after
                else:
                    position = after
                continue
            if line[position] == "[":
                bracket = _parse_bracket(line, position)
                if bracket is None:
                    position += 1
                    continue
                text, after = bracket
                if text.startswith("^"):  # footnote reference
                    position = after
                    continue
                if after < len(line) and line[after] == "(":
                    parsed = _parse_inline_destination(line, after)
                    if parsed is None:
                        position = after
                        continue
                    target, _title, end = parsed
                    add_link(line_index, position + 1, text,
                             target, "inline")
                    position = end
                    continue
                if after < len(line) and line[after] == "[":
                    label_bracket = _parse_bracket(line, after)
                    if label_bracket is not None:
                        label, end = label_bracket
                        reference = label if label.strip() else text
                        target = definitions.get(
                            _normalise_label(reference))
                        if target is None:
                            file.links.append(AnchorLink(
                                source=source, line=line_index + 1,
                                column=position + 1, text=text,
                                target="", fragment="",
                                style="reference",
                                reference=reference,
                                status="unresolved"))
                            file.issues.append(AnchorIssue(
                                line=line_index + 1,
                                kind="unresolved_reference",
                                message=f"reference [{reference}] "
                                        "has no definition"))
                        else:
                            add_link(line_index, position + 1, text,
                                     target, "reference", reference)
                        position = end
                        continue
                target = definitions.get(_normalise_label(text))
                if target is not None:
                    add_link(line_index, position + 1, text, target,
                             "reference", text)
                position = after
                continue
            a_match = _A_TAG_RE.match(line, position)
            if a_match:
                parsed_tag = _parse_a_tag(line, position)
                if parsed_tag is not None:
                    attrs, end = parsed_tag
                    if attrs.get("href"):
                        add_link(line_index, position + 1, "",
                                 attrs["href"], "html")
                    position = end
                    continue
            position += 1

    file.issues.sort(key=lambda issue: (issue.line, issue.kind))
    return file



def _anchors_file(path: Path, label: str) -> AnchorsFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return AnchorsFile(path=label,
                           error=f"could not read: {exc}")
    file = extract_anchors(text, source=label)
    file.path = label
    return file


def _has_symlink_component(base: Path, relative: str) -> bool:
    """True when reaching *relative* from *base* crosses a symlink."""
    current = base
    for part in Path(relative).parts:
        if part in ("", "."):
            continue
        current = current / part
        if current.is_symlink():
            return True
    return False


def _resolve_cross_file(report: AnchorsReport, root: Path,
                        sources: list[Path]) -> None:
    """Resolve every cross-file fragment against its target file."""
    scanned: dict[str, AnchorsFile] = {}
    for source_path, file in zip(sources, report.files):
        key = os.path.normpath(os.path.abspath(source_path))
        scanned[key] = file
    cache: dict[str, AnchorsFile | None] = {}

    for source_path, file in zip(sources, report.files):
        for link in file.links:
            if not link.target_file or link.status != "unchecked":
                continue
            written = link.target_file
            destination = source_path.parent / written
            key = os.path.normpath(os.path.abspath(destination))
            target = scanned.get(key)
            if target is not None:
                link.target_file = target.path
            elif _has_symlink_component(source_path.parent, written):
                link.status = "symlinked_target"
                file.issues.append(AnchorIssue(
                    line=link.line, kind="symlinked_target",
                    message=f"anchor link target {written} is "
                            "reached through a symlink; symlinks "
                            "are not followed"))
                continue
            elif not destination.is_file():
                link.status = "missing_file"
                file.issues.append(AnchorIssue(
                    line=link.line, kind="missing_target_file",
                    message=f"anchor link target {written} does "
                            "not exist"))
                continue
            else:
                if key not in cache:
                    try:
                        text = destination.read_bytes().decode(
                            "utf-8")
                    except (OSError, UnicodeDecodeError):
                        cache[key] = None
                    else:
                        cache[key] = extract_anchors(
                            text, source=written)
                target = cache[key]
                if target is None:
                    link.status = "unreadable_target"
                    file.issues.append(AnchorIssue(
                        line=link.line, kind="unreadable_target",
                        message=f"anchor link target {written} "
                                "could not be read as UTF-8"))
                    continue
            if target.error:
                link.status = "unreadable_target"
                file.issues.append(AnchorIssue(
                    line=link.line, kind="unreadable_target",
                    message=f"anchor link target {written} could "
                            "not be read as UTF-8"))
                continue
            if link.fragment in target.anchor_names:
                link.status = "ok"
                for heading in target.headings:
                    if heading.anchor == link.fragment:
                        heading.references += 1
                        break
            else:
                link.status = "broken"
                link.suggestion = _suggest(
                    link.fragment, target.anchor_names)
                message = (f"anchor #{link.fragment} matches no "
                           f"heading in {link.target_file}")
                if link.suggestion:
                    message += \
                        f" (did you mean #{link.suggestion}?)"
                file.issues.append(AnchorIssue(
                    line=link.line, kind="broken_anchor",
                    message=message))
        file.issues.sort(key=lambda issue: (issue.line, issue.kind))


def build_anchors(path: str | Path) -> AnchorsReport:
    """Check anchor links in the file, skill, or library at *path*.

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
        report = AnchorsReport(
            path=str(path), kind="file",
            files=[_anchors_file(root, root.name)])
        _resolve_cross_file(report, root, [root])
        return report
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
    report = AnchorsReport(
        path=str(path), kind=kind,
        files=[_anchors_file(candidate,
                             candidate.relative_to(root).as_posix())
               for candidate in candidates])
    _resolve_cross_file(report, root, candidates)
    return report


def render_anchors(report: AnchorsReport) -> str:
    """The report as text: one section per file, headings, links."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['headings']} heading(s), "
             f"{summary['links']} anchor link(s), "
             f"{summary['broken']} broken, "
             f"{summary['duplicate_headings']} duplicate heading(s), "
             f"{summary['issues']} issue(s), "
             f"{summary['errors']} error(s)"]
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.headings)} "
                     f"heading(s), {len(file.links)} anchor "
                     f"link(s), {len(file.issues)} issue(s)")
        if not file.headings and not file.explicit_anchors:
            lines.append("  (no headings)")
        for heading in file.headings:
            line = (f"  #{heading.anchor} — {heading.text!r} "
                    f"(level {heading.level}, line {heading.line})")
            if heading.duplicate:
                line += " [duplicate]"
            if heading.references:
                line += f", {heading.references} reference(s)"
            lines.append(line)
        for anchor in file.explicit_anchors:
            lines.append(f"  #{anchor.name} — explicit HTML anchor "
                         f"(line {anchor.line})")
        if not file.links:
            lines.append("  (no anchor links)")
        for link in file.links:
            shown = (f'<a href="{link.target}">'
                     if link.style == "html"
                     else f"[{link.text}]({link.target})")
            line = (f"  {file.path}:{link.line}: {shown} "
                    f"— {link.status}")
            if link.suggestion:
                line += f" (did you mean #{link.suggestion}?)"
            lines.append(line)
        for issue in file.issues:
            lines.append(f"  issue line {issue.line}: "
                         f"{issue.message}")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def _is_source(report: AnchorsReport, destination: Path) -> bool:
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


def write_anchors(report: AnchorsReport, output: str | Path, *,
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
            else render_anchors(report))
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
