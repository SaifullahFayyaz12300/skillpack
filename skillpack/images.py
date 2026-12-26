"""Extract Markdown image references and check them for defects.

``links`` inventories every link and image as one list; ``images``
is the close look at the pictures alone — every image reference in
every Markdown file under a skill folder or a library directory
(or one single Markdown file), with its alt text, source, title,
and whether that source is local or remote::

    skills/alpha (skill): 2 file(s), 3 image(s), 2 local, 1 remote, 1 issue(s)
    SKILL.md — 2 image(s)
      line 9: ![Flow diagram](img/flow.png) — local, 4213 byte(s)
      line 14: ![](https://example.com/banner.png) — remote
        issue line 14: alt text is empty

Three spellings are extracted: inline (``![alt](src "title")``,
including the ``<src with spaces>`` form), reference style
(``![alt][label]``, collapsed ``![alt][]``, and shortcut ``![alt]``
when a ``[label]: src`` definition exists in the same file; the
first definition of a label wins, as in CommonMark), and HTML
``<img src=... alt=...>`` tags. Alt text may contain nested
brackets. Frontmatter, fenced code blocks, inline code spans, and
HTML comments are skipped — an image shown as an example is not an
image — and an escaped ``\\!`` is literal text.

Defects are reported as issues with line numbers instead of being
dropped: missing alt attribute (HTML) or empty/whitespace alt
text, generic alt text (``image``, ``photo``, …), alt text that
just repeats the file name, an empty or fragment-only source, a
reference with no definition, a duplicate reference definition, an
unsupported scheme (anything but http/https, ``data:image/…``, and
``file:``), a ``data:`` URI that is not an image, and — for local
sources, resolved relative to the Markdown file that references
them, URL-decoded, query/fragment ignored — a path that does not
exist (``broken_local``), points at a folder or non-regular file,
points at a file whose extension is not an image extension, or
reaches the image through a symlink. Symlinks are never followed:
a symlinked ``PATH``, file, or folder is refused or skipped, a
local image behind a symlink is flagged and not read through, and
caches (``__pycache__``, ``.git``, ``.pytest_cache``) are excluded.
Remote images are classified, never fetched (no network, ever).
``--strict`` turns any issue into exit 1 for CI, so a skill whose
pictures would render broken or undescribed fails the check.

``PATH`` is one skill folder (it contains ``SKILL.md``), a library
directory whose immediate, non-hidden subfolders containing
``SKILL.md`` are its skills (as with ``tables``/``codeblocks``;
every Markdown file under it is scanned), or a single
``.md``/``.markdown`` file. A file that cannot be read as UTF-8
is reported as an error on that file and never stops the rest; a
missing path, a non-Markdown file, or a library with no skill
folders is an error for the whole command. Nothing is written
unless an output file is given, and that write is atomic
(temporary file in the same folder, then rename, keeping an
existing file's permissions) and refuses a symlinked destination.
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
from urllib.parse import unquote, urlsplit

from .core import SkillpackError
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .toc import _FENCE_RE, _body_start
from .validate import SKILL_FILENAME

_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")
_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_REF_DEF_RE = re.compile(
    r"^ {0,3}\[([^\]]+)\]:[ \t]*"
    r"(?:<([^>]*)>|(\S+))?"
    r"(?:[ \t]+(?:\"([^\"]*)\"|'([^']*)'|\(([^)]*)\)))?"
    r"[ \t]*$")
_TITLE_ONLY_RE = re.compile(
    r"^[ \t]+(?:\"([^\"]*)\"|'([^']*)'|\(([^)]*)\))[ \t]*$")
_IMG_TAG_RE = re.compile(r"<img(?=[\s/>])", re.IGNORECASE)
_ATTR_RE = re.compile(
    r"([A-Za-z_:][A-Za-z0-9_.:-]*)\s*(?:=\s*"
    r"(?:\"([^\"]*)\"|'([^']*)'|([^\s\"'=<>`]+)))?")
_IMAGE_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".svgz",
    ".avif", ".bmp", ".ico", ".tif", ".tiff", ".jxl", ".heic",
    ".heif",
})
_GENERIC_ALT = frozenset({
    "image", "img", "photo", "picture", "graphic", "screenshot",
    "untitled", "alt", "alt text", "placeholder",
})


@dataclass
class ImageIssue:
    """One defect in an image reference: what, and on which line."""

    line: int  # 1-based
    kind: str  # missing_alt | empty_alt | generic_alt |
    #            redundant_alt | empty_source | missing_source |
    #            unresolved_reference | duplicate_reference |
    #            unsupported_scheme | not_image_data | broken_local |
    #            not_a_file | not_image_extension | symlinked_image
    message: str

    def to_dict(self) -> dict:
        return {"line": self.line, "kind": self.kind,
                "message": self.message}


@dataclass
class MarkdownImage:
    """One extracted image reference and where it was found."""

    source: str  # root-relative POSIX path; "" for bare text
    line: int  # 1-based
    alt: str | None  # None: HTML <img> with no alt attribute
    src: str  # as written (reference style: the resolved target)
    title: str | None = None
    style: str = "inline"  # "inline" | "reference" | "html"
    reference: str | None = None  # label used, reference style only
    kind: str = "unknown"  # local | remote | data | other | unknown
    exists: bool | None = None  # local only; None when unchecked
    size_bytes: int | None = None  # local regular file only
    issues: list[ImageIssue] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "line": self.line,
            "alt": self.alt,
            "src": self.src,
            "title": self.title,
            "style": self.style,
            "reference": self.reference,
            "kind": self.kind,
            "exists": self.exists,
            "size_bytes": self.size_bytes,
            "issues": [issue.to_dict() for issue in self.issues],
        }


@dataclass
class ImagesFile:
    """One Markdown file's images (or why it could not be read)."""

    path: str  # root-relative POSIX path; the file name for one file
    images: list[MarkdownImage] = field(default_factory=list)
    issues: list[ImageIssue] = field(default_factory=list)
    # file-level issues (duplicate reference definitions)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "images": [image.to_dict() for image in self.images],
            "issues": [issue.to_dict() for issue in self.issues],
            "error": self.error,
        }


@dataclass
class ImagesReport:
    """Images of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    files: list[ImagesFile] = field(default_factory=list)

    @property
    def images(self) -> list[MarkdownImage]:
        return [image for file in self.files for image in file.images]

    @property
    def any_issues(self) -> bool:
        return any(image.issues for image in self.images) or \
            any(file.issues for file in self.files)

    @property
    def summary(self) -> dict:
        images = self.images
        summary = {
            "files": len(self.files),
            "images": len(images),
            "local": 0, "remote": 0, "data": 0,
            "other": 0, "unknown": 0,
            "inline": 0, "reference": 0, "html": 0,
            "missing_alt": sum(
                1 for image in images
                if image.alt is None or not image.alt.strip()),
            "broken": sum(
                1 for image in images
                if any(issue.kind == "broken_local"
                       for issue in image.issues)),
            "unique_sources": len({image.src for image in images
                                   if image.src}),
            "local_bytes": sum(image.size_bytes or 0
                               for image in images),
            "issues": sum(len(image.issues) for image in images)
                      + sum(len(file.issues) for file in self.files),
            "errors": sum(1 for file in self.files if file.error),
        }
        for image in images:
            summary[image.kind] += 1
            summary[image.style] += 1
        return summary

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "summary": self.summary,
            "files": [file.to_dict() for file in self.files],
        }


def _normalise_label(label: str) -> str:
    return " ".join(label.split()).casefold()


def _visible_lines(lines: list[str]) -> list[str | None]:
    """Body lines with fences/frontmatter removed, else the line.

    Returns one entry per input line: ``None`` for frontmatter,
    fence markers, and fenced content; the line itself otherwise.
    """
    visible: list[str | None] = [None] * len(lines)
    fence_char = ""
    fence_len = 0
    for index in range(_body_start(lines), len(lines)):
        line = lines[index]
        match = _FENCE_RE.match(line)
        if fence_char:
            if match and match.group(1)[0] == fence_char \
                    and len(match.group(1)) >= fence_len \
                    and not match.group(2).strip():
                fence_char = ""
            continue
        if match and not (match.group(1)[0] == "`"
                          and "`" in match.group(2)):
            fence_char = match.group(1)[0]
            fence_len = len(match.group(1))
            continue
        visible[index] = line
    return visible


def _mask_code_spans(line: str) -> str:
    """*line* with matched backtick code spans blanked to spaces."""
    chars = list(line)
    index = 0
    while index < len(line):
        if line[index] != "`":
            index += 1
            continue
        run = 1
        while index + run < len(line) and line[index + run] == "`":
            run += 1
        closing = line.find("`" * run, index + run)
        # The closing run must be exactly this long, not part of a
        # longer run.
        while closing != -1 and (
                (closing + run < len(line)
                 and line[closing + run] == "`")
                or line[closing - 1] == "`"):
            closing = line.find("`" * run, closing + 1)
        if closing == -1:
            index += run
            continue
        for position in range(index, closing + run):
            chars[position] = " "
        index = closing + run
    return "".join(chars)


def _mask_comments(lines: list[str | None]) -> list[str | None]:
    """Blank HTML comments (which may span lines) in visible lines."""
    masked: list[str | None] = []
    in_comment = False
    for line in lines:
        if line is None:
            masked.append(None)
            continue
        chars = list(line)
        index = 0
        while index < len(line):
            if in_comment:
                end = line.find("-->", index)
                stop = len(line) if end == -1 else end + 3
                for position in range(index, stop):
                    chars[position] = " "
                in_comment = end == -1
                index = stop
            elif line.startswith("<!--", index):
                in_comment = True
            else:
                index += 1
        masked.append("".join(chars))
    return masked


def _parse_bracket(text: str, start: int) -> tuple[str, int] | None:
    """Bracketed text at *start* (a ``[``): (inner, index past ``]``).

    Nested balanced brackets and backslash escapes are honoured.
    """
    depth = 0
    index = start
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            index += 2
            continue
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return text[start + 1:index], index + 1
        index += 1
    return None


def _parse_inline_destination(
        text: str, start: int) -> tuple[str, str | None, int] | None:
    """``(src "title")`` at *start*: (src, title, index past ``)``)."""
    index = start + 1
    while index < len(text) and text[index] in " \t":
        index += 1
    if index < len(text) and text[index] == "<":
        end = index + 1
        while end < len(text) and text[end] != ">":
            end += 2 if text[end] == "\\" else 1
        if end >= len(text):
            return None
        src = text[index + 1:end].replace("\\>", ">")
        index = end + 1
    else:
        depth = 0
        begin = index
        while index < len(text):
            char = text[index]
            if char == "\\" and index + 1 < len(text):
                index += 2
                continue
            if char == "(":
                depth += 1
            elif char == ")":
                if depth == 0:
                    break
                depth -= 1
            elif char in " \t" and depth == 0:
                break
            index += 1
        src = text[begin:index]
    title = None
    skipped = index
    while index < len(text) and text[index] in " \t":
        index += 1
    if index < len(text) and text[index] in "\"'(" and index > skipped:
        closer = ")" if text[index] == "(" else text[index]
        end = text.find(closer, index + 1)
        if end == -1:
            return None
        title = text[index + 1:end]
        index = end + 1
        while index < len(text) and text[index] in " \t":
            index += 1
    if index >= len(text) or text[index] != ")":
        return None
    return src, title, index + 1


def _parse_img_tag(
        text: str, start: int) -> tuple[dict[str, str | None], int] | None:
    """HTML ``<img ...>`` at *start*: (attributes, index past ``>``).

    Attribute names are lowercased, values entity-decoded; a
    valueless attribute maps to ``None``. The first occurrence of
    an attribute wins, as in HTML.
    """
    index = start + 4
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
    for match in _ATTR_RE.finditer(text[start + 4:index]):
        name = match.group(1).lower()
        if name in attrs:
            continue
        value = next((group for group in match.groups()[1:]
                      if group is not None), None)
        attrs[name] = html.unescape(value) if value is not None else None
    return attrs, index + 1


def _check_alt(image: MarkdownImage) -> None:
    line = image.line
    if image.alt is None:
        image.issues.append(ImageIssue(
            line=line, kind="missing_alt",
            message="img tag has no alt attribute"))
        return
    alt = image.alt.strip()
    if not alt:
        image.issues.append(ImageIssue(
            line=line, kind="empty_alt",
            message="alt text is empty"))
        return
    if alt.casefold() in _GENERIC_ALT:
        image.issues.append(ImageIssue(
            line=line, kind="generic_alt",
            message=f"alt text {alt!r} describes no particular image"))
        return
    filename = unquote(urlsplit(image.src).path).rsplit("/", 1)[-1]
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    squashed = re.sub(r"[-_]+", " ", alt).casefold()
    for candidate in (filename, stem,
                      re.sub(r"[-_]+", " ", stem)):
        if candidate and squashed == candidate.casefold():
            image.issues.append(ImageIssue(
                line=line, kind="redundant_alt",
                message=f"alt text {alt!r} just repeats the "
                        f"file name {filename!r}"))
            return


def _check_local(image: MarkdownImage, base_dir: Path,
                 local_path: str) -> None:
    """Existence/type checks for a local source, symlinks unfollowed."""
    candidate = Path(local_path)
    if candidate.is_absolute():
        if candidate.is_symlink():
            image.issues.append(ImageIssue(
                line=image.line, kind="symlinked_image",
                message=f"local image is a symlink, not followed: "
                        f"{image.src}"))
            return
    else:
        walked = base_dir
        for part in candidate.parts:
            if part in ("", "."):
                continue
            walked = walked / part
            if walked.is_symlink():
                image.issues.append(ImageIssue(
                    line=image.line, kind="symlinked_image",
                    message=f"local image is reached through a "
                            f"symlink, not followed: {image.src}"))
                return
        candidate = Path(os.path.normpath(base_dir / candidate))
    if not os.path.lexists(candidate):
        image.exists = False
        image.issues.append(ImageIssue(
            line=image.line, kind="broken_local",
            message=f"local image does not exist: {image.src}"))
        return
    image.exists = True
    if not candidate.is_file():
        image.issues.append(ImageIssue(
            line=image.line, kind="not_a_file",
            message=f"local image is not a regular file: {image.src}"))
        return
    try:
        image.size_bytes = candidate.stat().st_size
    except OSError:
        image.size_bytes = None
    if candidate.suffix.lower() not in _IMAGE_SUFFIXES:
        image.issues.append(ImageIssue(
            line=image.line, kind="not_image_extension",
            message=f"local image has a non-image extension: "
                    f"{image.src}"))


def _classify(image: MarkdownImage, base_dir: Path | None, *,
              unresolved: bool = False,
              missing_source: bool = False) -> None:
    """Fill kind/exists/size and defect issues for one image."""
    _check_alt(image)
    src = image.src.strip()
    image.src = src
    if unresolved:
        image.issues.append(ImageIssue(
            line=image.line, kind="unresolved_reference",
            message=f"reference [{image.reference}] has no "
                    "definition in this file"))
        return
    if not src:
        image.issues.append(ImageIssue(
            line=image.line,
            kind="missing_source" if missing_source else "empty_source",
            message="img tag has no src attribute" if missing_source
            else "image source is empty"))
        return
    if src.startswith("#"):
        image.issues.append(ImageIssue(
            line=image.line, kind="empty_source",
            message=f"image source is only a fragment: {src}"))
        return
    if src.startswith("//"):
        image.kind = "remote"
        return
    scheme_match = _SCHEME_RE.match(src)
    if scheme_match and not _DRIVE_RE.match(src):
        scheme = scheme_match.group(1).lower()
        if scheme in ("http", "https"):
            image.kind = "remote"
        elif scheme == "data":
            image.kind = "data"
            if not src.lower().startswith("data:image/"):
                image.issues.append(ImageIssue(
                    line=image.line, kind="not_image_data",
                    message="data URI is not an image "
                            "(expected data:image/…)"))
        elif scheme == "file":
            image.kind = "local"
            if base_dir is not None:
                _check_local(image, base_dir,
                             unquote(urlsplit(src).path))
        else:
            image.kind = "other"
            image.issues.append(ImageIssue(
                line=image.line, kind="unsupported_scheme",
                message=f"image source uses unsupported scheme "
                        f"{scheme!r}: {src}"))
        return
    image.kind = "local"
    if base_dir is not None:
        _check_local(image, base_dir, unquote(urlsplit(src).path))


def _extract(text: str, *, source: str,
             base_dir: Path | None) -> tuple[list[MarkdownImage],
                                              list[ImageIssue]]:
    lines = text.splitlines()
    visible = _mask_comments(_visible_lines(lines))

    # Reference definitions first: they may follow their uses.
    definitions: dict[str, tuple[str, str | None]] = {}
    file_issues: list[ImageIssue] = []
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
        src = match.group(2) if match.group(2) is not None \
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
        if src is None:
            index += 1
            continue  # "[label]:" alone defines nothing
        if label in definitions:
            file_issues.append(ImageIssue(
                line=def_index + 1,
                kind="duplicate_reference",
                message=f"reference [{match.group(1)}] is defined "
                        "again; the first definition wins"))
        else:
            definitions[label] = (src, title)
        index += 1

    images: list[MarkdownImage] = []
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
                    src, title, position = parsed
                    image = MarkdownImage(
                        source=source, line=line_index + 1,
                        alt=alt, src=src, title=title, style="inline")
                    _classify(image, base_dir)
                    images.append(image)
                    continue
                if after < len(line) and line[after] == "[":
                    label_bracket = _parse_bracket(line, after)
                    if label_bracket is not None:
                        label, position = label_bracket
                        reference = label if label.strip() else alt
                        target = definitions.get(
                            _normalise_label(reference))
                        image = MarkdownImage(
                            source=source, line=line_index + 1,
                            alt=alt,
                            src=target[0] if target else "",
                            title=target[1] if target else None,
                            style="reference", reference=reference)
                        _classify(image, base_dir,
                                  unresolved=target is None)
                        images.append(image)
                        continue
                target = definitions.get(_normalise_label(alt))
                if target is not None:
                    image = MarkdownImage(
                        source=source, line=line_index + 1, alt=alt,
                        src=target[0], title=target[1],
                        style="reference", reference=alt)
                    _classify(image, base_dir)
                    images.append(image)
                position = after
                continue
            img_match = _IMG_TAG_RE.match(line, position)
            if img_match:
                parsed_tag = _parse_img_tag(line, position)
                if parsed_tag is not None:
                    attrs, position = parsed_tag
                    image = MarkdownImage(
                        source=source, line=line_index + 1,
                        alt=attrs.get("alt"),
                        src=attrs.get("src") or "",
                        title=attrs.get("title"), style="html")
                    _classify(image, base_dir,
                              missing_source="src" not in attrs)
                    images.append(image)
                    continue
            position += 1
    return images, file_issues


def extract_images(text: str, *, source: str = "",
                   base_dir: str | Path | None = None
                   ) -> list[MarkdownImage]:
    """The image references in one Markdown document's *text*.

    In document order, each tagged with *source*. Frontmatter,
    fenced code, code spans, and HTML comments are skipped. Local
    sources are checked on disk only when *base_dir* (the folder
    the document lives in) is given; without it they are classified
    ``local`` with ``exists`` left ``None``.
    """
    images, _file_issues = _extract(
        text, source=source,
        base_dir=Path(base_dir) if base_dir is not None else None)
    return images


def _images_file(path: Path, label: str) -> ImagesFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return ImagesFile(path=label, error=f"could not read: {exc}")
    images, issues = _extract(text, source=label, base_dir=path.parent)
    return ImagesFile(path=label, images=images, issues=issues)


def build_images(path: str | Path) -> ImagesReport:
    """Extract images from the file, skill, or library at *path*.

    Per-file read problems are reported on that file and never stop
    the rest. A missing path, a symlinked path, a file that is not
    Markdown, a directory that is neither a skill nor a library with
    skill folders, or a folder with no readable Markdown files
    (only symlinked ones, say) raises :class:`SkillpackError`.
    Nothing is written; remote images are never fetched.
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
        return ImagesReport(
            path=str(path), kind="file",
            files=[_images_file(root, root.name)])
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
    files = [_images_file(candidate,
                          candidate.relative_to(root).as_posix())
             for candidate in _markdown_files(root)]
    if not files:
        raise SkillpackError(
            f"no Markdown files to scan in {path} "
            "(symlinks are not followed, caches are excluded)")
    return ImagesReport(path=str(path), kind=kind, files=files)


def _render_image(image: MarkdownImage) -> str:
    if image.style == "html":
        shown = f'<img src="{image.src}"'
        if image.alt is not None:
            shown += f' alt="{image.alt}"'
        shown += ">"
    elif image.style == "reference":
        shown = f"![{image.alt or ''}][{image.reference or ''}]"
        if image.src:
            shown += f" -> {image.src}"
    else:
        shown = f"![{image.alt or ''}]({image.src}"
        if image.title:
            shown += f' "{image.title}"'
        shown += ")"
    if image.kind == "local" and image.size_bytes is not None:
        status = f"local, {image.size_bytes} byte(s)"
    elif image.kind == "local" and image.exists is False:
        status = "local, missing"
    elif any(issue.kind == "symlinked_image"
             for issue in image.issues):
        status = f"{image.kind}, symlinked (not followed)"
    else:
        status = image.kind
    return f"  line {image.line}: {shown} — {status}"


def render_images(report: ImagesReport) -> str:
    """The report as text: one section per file, issues inline."""
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['images']} image(s), "
             f"{summary['local']} local, "
             f"{summary['remote']} remote, "
             f"{summary['issues']} issue(s)"]
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.images)} image(s)")
        if not file.images:
            lines.append("  (no images)")
        for image in file.images:
            lines.append(_render_image(image))
            lines.extend(
                f"    issue line {issue.line}: {issue.message}"
                for issue in image.issues)
        lines.extend(
            f"  issue line {issue.line}: {issue.message}"
            for issue in file.issues)
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def write_images(report: ImagesReport, output: str | Path, *,
                 as_json: bool = False) -> Path:
    """Write *report* to *output* atomically; return the file.

    Text by default, the ``--json`` shape with *as_json*. Parent
    folders are created and an existing file is overwritten,
    keeping its permissions; a symlinked destination is refused —
    symlinks are never followed. The write goes to a temporary
    file in the same folder and is renamed over the destination,
    so a failure never leaves a half-written report. Raises
    :class:`SkillpackError` on refusal or write failure.
    """
    destination = Path(output).expanduser()
    if destination.is_symlink():
        raise SkillpackError(
            f"refusing to write through a symlink: {output}")
    text = (json.dumps(report.to_dict(), indent=2) + "\n" if as_json
            else render_images(report))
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
