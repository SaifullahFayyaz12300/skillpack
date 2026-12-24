"""Render a skill as one self-contained, paste-ready prompt.

Skill folders only work in tools that know how to load them. Every
other assistant — a chat window, a different vendor's app, a plain
API call — needs the instructions as plain text. ``prompt`` flattens
one skill folder, or every skill in a library directory, into a
single Markdown document a person can paste anywhere::

    # Skill: video-captions

    > Write timed captions for short vertical videos...

    <the SKILL.md instruction body>

    ## Supporting files

    ### `examples/timing.csv`

    ```csv
    ...
    ```

The frontmatter becomes a title, a one-line description quote, and
version/author/tags when declared; the instruction body follows
verbatim (line endings normalised to LF). Supporting files are
inlined after the body, sorted by relative path, each in a fenced
code block whose fence is longer than any backtick run inside the
file, so a template containing ``` cannot break out of its block.

Inlining is deliberately conservative, because the result is meant
to be pasted into third-party tools:

- hidden files and folders (``.env``, ``.git/`` …) and caches are
  never inlined — they are listed as omitted instead;
- symlinked files and folders are not followed, so a link cannot
  pull content from outside the skill folder into the prompt;
- binary files (a NUL byte, or not valid UTF-8) and files larger
  than ``--max-file-bytes`` (default 64 KiB) are listed as omitted
  with their size, never truncated silently.

``--no-files`` renders only the frontmatter summary and body, still
listing the supporting file names so the reader knows they exist.
A skill whose frontmatter does not parse still renders — the whole
file becomes the body, with a note saying so — because a broken
skill is exactly the one its author may need to paste somewhere for
help. Only an unreadable or non-UTF-8 ``SKILL.md`` is an error, and
one bad skill never stops the rest of a library.

``PATH`` is one skill folder (it contains ``SKILL.md``) or a
library directory whose immediate, non-hidden subfolders containing
``SKILL.md`` are its skills, as with ``fmt``/``toc``/``readme``.
Nothing is written by this module; the CLI prints the prompt or
writes it to ``-o FILE``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .frontmatter import FrontmatterError, parse_frontmatter, text_field
from .stats import _IGNORED_DIRS, _IGNORED_FILES
from .validate import SKILL_FILENAME

DEFAULT_PROMPT_MAX_FILE_BYTES = 65536

_BACKTICK_RUN_RE = re.compile(r"`+")
_LANGUAGE_RE = re.compile(r"[^a-z0-9+#-]")


def _check_max_file_bytes(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise SkillpackError(
            f"max file bytes must be a non-negative integer, "
            f"got {value!r}")
    return value


def _one_line(text: str) -> str:
    """Frontmatter text collapsed onto one line for headings."""
    return " ".join(text.split())


def _fence_for(content: str) -> str:
    """A backtick fence longer than any run inside *content*."""
    longest = max((len(run) for run in _BACKTICK_RUN_RE.findall(content)),
                  default=0)
    return "`" * max(3, longest + 1)


def _language_for(path: Path) -> str:
    suffix = path.suffix.lower().lstrip(".")
    return _LANGUAGE_RE.sub("", suffix)


@dataclass
class PromptFile:
    """One supporting file: inlined, listed, or omitted with a reason."""

    path: str  # skill-relative, POSIX separators
    status: str  # "included" | "listed" | "omitted"
    size: int = 0
    reason: str | None = None

    def to_dict(self) -> dict:
        return {"path": self.path, "status": self.status,
                "size": self.size, "reason": self.reason}


@dataclass
class SkillPrompt:
    """The rendered prompt for one skill folder."""

    name: str
    path: Path
    status: str = "ok"  # "ok" | "error"
    description: str = ""
    version: str | None = None
    author: str | None = None
    tags: list[str] = field(default_factory=list)
    frontmatter_error: str | None = None
    markdown: str = ""
    files: list[PromptFile] = field(default_factory=list)
    error: str | None = None

    @property
    def included(self) -> int:
        return sum(1 for f in self.files if f.status == "included")

    @property
    def omitted(self) -> int:
        return sum(1 for f in self.files if f.status == "omitted")

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "path": str(self.path),
            "status": self.status,
            "description": self.description,
            "version": self.version,
            "author": self.author,
            "tags": list(self.tags),
            "frontmatter_error": self.frontmatter_error,
            "files": [f.to_dict() for f in self.files],
            "markdown": self.markdown,
            "error": self.error,
        }


@dataclass
class PromptReport:
    """Rendered prompts for a skill folder or a whole library."""

    path: Path
    kind: str  # "skill" | "library"
    include_files: bool = True
    max_file_bytes: int = DEFAULT_PROMPT_MAX_FILE_BYTES
    skills: list[SkillPrompt] = field(default_factory=list)

    @property
    def markdown(self) -> str:
        """Every rendered skill, separated by a horizontal rule."""
        rendered = [s.markdown for s in self.skills if s.markdown]
        return "\n---\n\n".join(rendered)

    @property
    def summary(self) -> dict:
        text = self.markdown
        return {
            "skills": len(self.skills),
            "ok": sum(1 for s in self.skills if s.status == "ok"),
            "errors": sum(1 for s in self.skills
                          if s.status == "error"),
            "files_included": sum(s.included for s in self.skills),
            "files_omitted": sum(s.omitted for s in self.skills),
            "characters": len(text),
            "words": len(text.split()),
        }

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "kind": self.kind,
            "include_files": self.include_files,
            "max_file_bytes": self.max_file_bytes,
            "summary": self.summary,
            "skills": [s.to_dict() for s in self.skills],
            "markdown": self.markdown,
        }


def _supporting_files(folder: Path) -> list[tuple[Path, str, str | None]]:
    """(absolute path, relative POSIX path, refusal reason) rows.

    Caches are dropped entirely; hidden and symlinked entries are
    kept as rows with a refusal reason so the prompt can say they
    exist without inlining them. Symlinked folders are not walked.
    """
    rows: list[tuple[Path, str, str | None]] = []
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        here = Path(dirpath)
        kept = []
        for dirname in sorted(dirnames):
            child = here / dirname
            relative = child.relative_to(folder).as_posix()
            if dirname in _IGNORED_DIRS:
                continue
            if child.is_symlink():
                rows.append((child, relative, "symlinked folder"))
            elif dirname.startswith("."):
                rows.append((child, relative, "hidden folder"))
            else:
                kept.append(dirname)
        dirnames[:] = kept
        for filename in sorted(filenames):
            child = here / filename
            if here == folder and filename == SKILL_FILENAME:
                continue
            if filename in _IGNORED_FILES or filename.endswith(".pyc"):
                continue
            relative = child.relative_to(folder).as_posix()
            if child.is_symlink():
                rows.append((child, relative, "symlink"))
            elif filename.startswith("."):
                rows.append((child, relative, "hidden file"))
            elif any(part.startswith(".")
                     for part in Path(relative).parts[:-1]):
                rows.append((child, relative, "hidden folder"))
            else:
                rows.append((child, relative, None))
    rows.sort(key=lambda row: row[1])
    return rows


def _render_files(folder: Path, *, include_files: bool,
                  max_file_bytes: int) -> tuple[list[PromptFile], list[str]]:
    """PromptFile rows plus the Markdown lines for the files section."""
    files: list[PromptFile] = []
    lines: list[str] = []
    for absolute, relative, refusal in _supporting_files(folder):
        try:
            size = absolute.lstat().st_size
        except OSError:
            size = 0
        heading = (f"### {relative}" if "`" in relative
                   else f"### `{relative}`")
        if refusal is not None:
            files.append(PromptFile(relative, "omitted", size, refusal))
            lines += [heading, "",
                      f"_Not included: {refusal} ({size} bytes)._", ""]
            continue
        if not include_files:
            files.append(PromptFile(relative, "listed", size))
            continue
        if size > max_file_bytes:
            reason = (f"larger than --max-file-bytes "
                      f"({max_file_bytes} bytes)")
            files.append(PromptFile(relative, "omitted", size, reason))
            lines += [heading, "",
                      f"_Not included: {reason}; file is "
                      f"{size} bytes._", ""]
            continue
        try:
            raw = absolute.read_bytes()
        except OSError as exc:
            reason = f"could not read: {exc}"
            files.append(PromptFile(relative, "omitted", size, reason))
            lines += [heading, "", f"_Not included: {reason}._", ""]
            continue
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            content = ""
        if b"\x00" in raw or not content and raw:
            files.append(PromptFile(relative, "omitted", size,
                                    "binary file"))
            lines += [heading, "",
                      f"_Not included: binary file ({size} bytes)._", ""]
            continue
        content = content.replace("\r\n", "\n").replace("\r", "\n")
        fence = _fence_for(content)
        files.append(PromptFile(relative, "included", size))
        lines += [heading, "", f"{fence}{_language_for(absolute)}"]
        if content:
            lines.append(content.rstrip("\n"))
        lines += [fence, ""]
    return files, lines


def render_skill_prompt(folder: str | Path, *,
                        include_files: bool = True,
                        max_file_bytes: int = DEFAULT_PROMPT_MAX_FILE_BYTES
                        ) -> SkillPrompt:
    """Render the single skill folder at *folder* as a prompt."""
    _check_max_file_bytes(max_file_bytes)
    folder = Path(folder).expanduser()
    skill_file = folder / SKILL_FILENAME
    try:
        text = skill_file.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return SkillPrompt(
            name=folder.name, path=folder, status="error",
            error=f"could not read {SKILL_FILENAME}: {exc}")
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    result = SkillPrompt(name=folder.name, path=folder)
    try:
        fields, body = parse_frontmatter(text)
    except FrontmatterError as exc:
        result.frontmatter_error = str(exc)
        body = text
    else:
        result.name = _one_line(text_field(fields, "name")) or folder.name
        result.description = _one_line(text_field(fields, "description"))
        result.version = _one_line(text_field(fields, "version")) or None
        result.author = _one_line(text_field(fields, "author")) or None
        raw_tags = fields.get("tags")
        if isinstance(raw_tags, list):
            result.tags = [_one_line(tag) for tag in raw_tags
                           if _one_line(tag)]
        elif isinstance(raw_tags, str) and _one_line(raw_tags):
            result.tags = [_one_line(raw_tags)]

    lines = [f"# Skill: {result.name}", ""]
    if result.description:
        lines += [f"> {result.description}", ""]
    meta = []
    if result.version:
        meta.append(f"Version: {result.version}")
    if result.author:
        meta.append(f"Author: {result.author}")
    if result.tags:
        meta.append("Tags: " + ", ".join(result.tags))
    if meta:
        lines += [" · ".join(meta), ""]
    if result.frontmatter_error:
        lines += [f"> Note: {SKILL_FILENAME} frontmatter could not be "
                  f"parsed ({result.frontmatter_error}); the whole "
                  f"file is included below.", ""]
    body = body.strip("\n")
    lines += [body if body.strip() else
              f"_{SKILL_FILENAME} has no instruction body._", ""]

    files, file_lines = _render_files(
        folder, include_files=include_files,
        max_file_bytes=max_file_bytes)
    result.files = files
    if files:
        lines += ["## Supporting files", ""]
        if include_files:
            lines += file_lines
        else:
            lines += [f"- `{f.path}` ({f.size} bytes)"
                      + (f" — not included: {f.reason}"
                         if f.reason else "")
                      for f in files]
            lines.append("")
    result.markdown = "\n".join(lines).rstrip("\n") + "\n"
    return result


def build_prompt(path: str | Path, *, include_files: bool = True,
                 max_file_bytes: int = DEFAULT_PROMPT_MAX_FILE_BYTES
                 ) -> PromptReport:
    """Render the skill or library at *path* as paste-ready prompts.

    Per-skill problems (an unreadable ``SKILL.md``) are reported on
    that skill and never stop the rest. A missing path, a path that
    is not a directory, a library with no skill folders, or a
    negative ``max_file_bytes`` raises :class:`SkillpackError`.
    """
    _check_max_file_bytes(max_file_bytes)
    root = Path(path).expanduser()
    if not root.is_dir():
        raise SkillpackError(f"not a directory: {root}")
    if (root / SKILL_FILENAME).is_file():
        return PromptReport(
            path=root, kind="skill", include_files=include_files,
            max_file_bytes=max_file_bytes,
            skills=[render_skill_prompt(
                root, include_files=include_files,
                max_file_bytes=max_file_bytes)])
    folders = [
        child for child in sorted(root.iterdir(), key=lambda p: p.name)
        if not child.name.startswith(".")
        and child.is_dir()
        and (child / SKILL_FILENAME).is_file()
    ]
    if not folders:
        raise SkillpackError(
            f"no {SKILL_FILENAME} in {root} and no skill folders "
            f"inside it — pass a skill folder or a library directory")
    skills = [render_skill_prompt(child, include_files=include_files,
                                  max_file_bytes=max_file_bytes)
              for child in folders]
    skills.sort(key=lambda s: (s.name.casefold(), s.name, s.path.name))
    return PromptReport(path=root, kind="library",
                        include_files=include_files,
                        max_file_bytes=max_file_bytes, skills=skills)
