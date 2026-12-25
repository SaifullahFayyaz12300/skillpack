"""Extract fenced code blocks from a skill, library, or Markdown file.

``outline`` deliberately ignores fenced code — its words are
examples, not prose. ``codeblocks`` is the other side: every fenced
block (``` or ~~~) in every Markdown file under a skill folder or a
library directory (or one single Markdown file), with its source
file, line range, language, size, and the code itself::

    skills/alpha (skill): 2 file(s), 3 code block(s), 12 line(s), 240 byte(s)
    SKILL.md — 2 code block(s)
      lines 9-14, python, 4 line(s), 60 byte(s)
      ```python
      ...
      ```

The language is the first word of the fence's info string (the whole
info string is kept too); a fence with no info string has language
``""``. ``--lang LANG`` keeps only blocks in that language, matched
case-insensitively (``--lang ""`` keeps only unlabeled blocks).
Fence rules follow CommonMark as in ``outline``/``toc``: up to three
leading spaces, a closing fence uses the same character, is at least
as long as the opening one, and carries no info string; a backtick
fence's info string may not contain backticks (such a line is a
paragraph with code spans). Content lines have up to the opening
fence's indentation stripped. A block never closed runs to the end
of the file and is flagged ``closed: false`` rather than dropped.
Indented (four-space) code blocks are not extracted — only fenced
ones — and frontmatter is skipped. A block's ``lines`` counts its
content lines and ``bytes`` is the UTF-8 size of that content, one
``\\n`` per line; the content itself is included verbatim (after
the indentation strip) so the report is the extraction, not just an
inventory.

``PATH`` is one skill folder (it contains ``SKILL.md``), a library
directory whose immediate, non-hidden subfolders containing
``SKILL.md`` are its skills (as with ``outline``/``links``; every
Markdown file under it is scanned), or a single ``.md``/``.markdown``
file. Symlinks are never followed — a symlinked ``PATH``, file, or
folder is refused or skipped, never read through — and caches
(``__pycache__``, ``.git``, ``.pytest_cache``) are excluded. A file
that cannot be read as UTF-8 is reported as an error on that file
and never stops the rest; a missing path, a non-Markdown file, or a
library with no skill folders is an error for the whole command.
Nothing is written unless an output file is given, and that write
is atomic (temporary file in the same folder, then rename, keeping
an existing file's permissions) and refuses a symlinked
destination.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .outline import _MARKDOWN_SUFFIXES, _markdown_files
from .toc import _FENCE_RE, _body_start
from .validate import SKILL_FILENAME


def _check_lang(lang: str | None) -> str | None:
    if lang is not None and not isinstance(lang, str):
        raise SkillpackError(
            f"language filter must be a string, got {lang!r}")
    return lang


@dataclass
class CodeBlock:
    """One fenced code block and where it was found."""

    source: str  # root-relative POSIX path; "" for bare text
    start_line: int  # 1-based line of the opening fence
    end_line: int  # 1-based line of the closing fence (or last line)
    language: str = ""  # first word of the info string, as written
    info: str = ""  # whole info string, stripped
    content: str = ""  # code lines, each ending in "\n"
    closed: bool = True  # False: no closing fence before end of file

    @property
    def lines(self) -> int:
        return self.content.count("\n")

    @property
    def bytes(self) -> int:
        return len(self.content.encode("utf-8"))

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "language": self.language,
            "info": self.info,
            "lines": self.lines,
            "bytes": self.bytes,
            "closed": self.closed,
            "content": self.content,
        }


@dataclass
class CodeBlocksFile:
    """One Markdown file's code blocks (or why it could not be read)."""

    path: str  # root-relative POSIX path; the file name for one file
    blocks: list[CodeBlock] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "blocks": [block.to_dict() for block in self.blocks],
            "error": self.error,
        }


@dataclass
class CodeBlocksReport:
    """Code blocks of one file, one skill, or a whole library."""

    path: str
    kind: str  # "file" | "skill" | "library"
    lang: str | None = None  # language filter applied, if any
    files: list[CodeBlocksFile] = field(default_factory=list)

    @property
    def blocks(self) -> list[CodeBlock]:
        return [block for file in self.files for block in file.blocks]

    @property
    def summary(self) -> dict:
        blocks = self.blocks
        languages: dict[str, int] = {}
        for block in blocks:
            key = block.language.lower()
            languages[key] = languages.get(key, 0) + 1
        return {
            "files": len(self.files),
            "blocks": len(blocks),
            "lines": sum(block.lines for block in blocks),
            "bytes": sum(block.bytes for block in blocks),
            "languages": dict(sorted(languages.items())),
            "unclosed": sum(1 for block in blocks if not block.closed),
            "errors": sum(1 for file in self.files if file.error),
        }

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "kind": self.kind,
            "lang": self.lang,
            "summary": self.summary,
            "files": [file.to_dict() for file in self.files],
        }


def extract_codeblocks(text: str, *, source: str = "",
                       lang: str | None = None) -> list[CodeBlock]:
    """The fenced code blocks in one Markdown document's *text*.

    Blocks are in document order, each tagged with *source*. With
    *lang* given, only blocks whose language matches it
    case-insensitively are kept (``lang=""`` keeps only unlabeled
    blocks). Frontmatter is skipped; an unclosed fence yields a
    final block running to the end of the text, ``closed`` false.
    """
    _check_lang(lang)
    lines = text.splitlines()
    blocks: list[CodeBlock] = []
    fence_char = ""
    fence_len = 0
    fence_indent = 0
    start_line = 0
    info = ""
    content: list[str] = []

    def finish(end_line: int, closed: bool) -> None:
        language = info.split(None, 1)[0] if info else ""
        if lang is None or language.lower() == lang.lower():
            blocks.append(CodeBlock(
                source=source, start_line=start_line,
                end_line=end_line, language=language, info=info,
                content="".join(line + "\n" for line in content),
                closed=closed))

    for index in range(_body_start(lines), len(lines)):
        line = lines[index]
        match = _FENCE_RE.match(line)
        if fence_char:
            if match and match.group(1)[0] == fence_char \
                    and len(match.group(1)) >= fence_len \
                    and not match.group(2).strip():
                finish(index + 1, True)
                fence_char = ""
                content = []
            else:
                stripped = 0
                while stripped < fence_indent \
                        and stripped < len(line) \
                        and line[stripped] == " ":
                    stripped += 1
                content.append(line[stripped:])
            continue
        # A backtick fence's info string may not contain backticks;
        # such a line is a paragraph with code spans, not a fence.
        if match and not (match.group(1)[0] == "`"
                          and "`" in match.group(2)):
            fence_char = match.group(1)[0]
            fence_len = len(match.group(1))
            fence_indent = len(line) - len(line.lstrip(" "))
            start_line = index + 1
            info = match.group(2).strip()
            content = []
    if fence_char:
        finish(len(lines), False)
    return blocks


def _codeblocks_file(path: Path, label: str,
                     lang: str | None) -> CodeBlocksFile:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return CodeBlocksFile(path=label,
                              error=f"could not read: {exc}")
    return CodeBlocksFile(
        path=label,
        blocks=extract_codeblocks(text, source=label, lang=lang))


def build_codeblocks(path: str | Path, *,
                     lang: str | None = None) -> CodeBlocksReport:
    """Extract code blocks from the file, skill, or library at *path*.

    Per-file read problems are reported on that file and never stop
    the rest. A missing path, a symlinked path, a file that is not
    Markdown, a directory that is neither a skill nor a library with
    skill folders, a folder with no readable Markdown files (only
    symlinked ones, say), or a non-string *lang* raises
    :class:`SkillpackError`. Nothing is written.
    """
    _check_lang(lang)
    root = Path(path).expanduser()
    if root.is_symlink():
        raise SkillpackError(
            f"refusing to follow a symlink: {path}")
    if root.is_file():
        if root.suffix.lower() not in _MARKDOWN_SUFFIXES:
            raise SkillpackError(
                f"not a Markdown file: {path} — pass a .md file, a "
                "skill folder, or a library directory")
        return CodeBlocksReport(
            path=str(path), kind="file", lang=lang,
            files=[_codeblocks_file(root, root.name, lang)])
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
    files = [_codeblocks_file(candidate,
                              candidate.relative_to(root).as_posix(),
                              lang)
             for candidate in _markdown_files(root)]
    if not files:
        raise SkillpackError(
            f"no Markdown files to scan in {path} "
            "(symlinks are not followed, caches are excluded)")
    return CodeBlocksReport(path=str(path), kind=kind, lang=lang,
                            files=files)


def render_codeblocks(report: CodeBlocksReport) -> str:
    """The report as text: one section per file, blocks re-fenced.

    Each block is shown under a header (line range, language, size)
    and re-fenced with a fence longer than any backtick run starting
    a content line, so the code can be copied back out as Markdown
    even when it itself contains fences.
    """
    summary = report.summary
    lines = [f"{report.path} ({report.kind}): "
             f"{summary['files']} file(s), "
             f"{summary['blocks']} code block(s), "
             f"{summary['lines']} line(s), "
             f"{summary['bytes']} byte(s)"]
    if report.lang is not None:
        lines[0] += f" [lang: {report.lang or '(none)'}]"
    for file in report.files:
        if file.error:
            lines.append(f"{file.path} — error: {file.error}")
            continue
        lines.append(f"{file.path} — {len(file.blocks)} code block(s)")
        if not file.blocks:
            lines.append("  (no code blocks)")
        for block in file.blocks:
            language = block.language or "(no language)"
            unclosed = ", unclosed" if not block.closed else ""
            lines.append(
                f"  lines {block.start_line}-{block.end_line}, "
                f"{language}, {block.lines} line(s), "
                f"{block.bytes} byte(s){unclosed}")
            longest = 0
            for content_line in block.content.splitlines():
                stripped = content_line.lstrip(" ")
                run = len(stripped) - len(stripped.lstrip("`"))
                longest = max(longest, run)
            fence = "`" * max(3, longest + 1)
            lines.append(f"  {fence}{block.info}")
            lines.extend(f"  {content_line}" if content_line else ""
                         for content_line in
                         block.content.splitlines())
            lines.append(f"  {fence}")
    if summary["errors"]:
        lines.append(f"{summary['errors']} file(s) could not be read")
    return "\n".join(lines) + "\n"


def write_codeblocks(report: CodeBlocksReport,
                     output: str | Path, *,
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
            else render_codeblocks(report))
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
