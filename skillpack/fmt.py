"""Canonical formatting for ``SKILL.md`` frontmatter.

Skills are hand-written in many editors, so one library accumulates
every frontmatter style at once: fields in whatever order the
author typed them, block lists here and flow lists there, quoted
and unquoted scalars, CRLF line endings, three blank lines after
the closing ``---`` or none, and files that end without a newline.
None of that breaks parsing, but it makes diffs noisy and reviews
harder than they need to be. ``fmt`` is the one canonical shape:

- fields in a fixed order — ``name``, ``description``, ``version``,
  ``author``, ``tags``, then any other fields alphabetically
  (unknown fields are kept, never dropped; ``validate`` is the
  command that warns about them);
- one ``key: value`` line per field, lists in flow style
  (``tags: [video, captions]``), scalars unquoted unless quoting
  is needed to keep the value unambiguous (empty, leading
  punctuation, ``: `` or `` #`` inside, or a word another YAML
  reader would take for a boolean/number/null);
- exactly one blank line between the frontmatter and the body;
- LF line endings and exactly one trailing newline.

The instruction body itself is never rewritten — wording, heading
style, trailing spaces, and blank lines inside the body survive
byte for byte apart from the line-ending and final-newline rules
above. Formatting is idempotent: running it on its own output
changes nothing.

Two things are refused rather than silently mangled: comment lines
inside the frontmatter (the parser does not keep them, so
formatting would delete them) and a value that needs quoting but
contains both single and double quotes (no quoting style survives
this format's parser and a strict YAML reader at once). Both are
reported per skill and the file is left untouched, so one odd
skill never blocks formatting the rest of a library. A skill whose
frontmatter does not parse is likewise reported and skipped;
``fmt`` is not ``validate``, so a skill that merely fails
validation (short description, unknown field, ...) still formats.

``PATH`` is one skill folder (it contains ``SKILL.md``) or a
library directory whose immediate, non-hidden subfolders
containing ``SKILL.md`` are its skills, as with ``readme``.
Writing never follows a symlinked skill folder or a symlinked
``SKILL.md``, and an already-canonical file is not rewritten.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .frontmatter import FrontmatterError, parse_frontmatter, text_field
from .validate import SKILL_FILENAME

# The canonical field order: the known fields in the order a reader
# wants them, then everything else alphabetically.
FIELD_ORDER = ("name", "description", "version", "author", "tags")

# Words/numbers another YAML reader would not read back as the
# string this format means, so they are quoted to stay strings.
_AMBIGUOUS_RE = re.compile(
    r"^(?:true|false|yes|no|on|off|null|~"
    r"|[-+]?(?:\d[\d_]*\.?[\d_]*|\.\d+)(?:[eE][-+]?\d+)?"
    r"|[-+]?\.(?:inf|nan)"
    r"|\d{4}-\d{2}-\d{2}(?:[Tt ]\d{2}:\d{2}.*)?)$",
    re.IGNORECASE)
# A plain scalar may not start with any of these in YAML.
_PLAIN_BAD_START = "\"'[]{}#&*!|>%@`,"


def _needs_quotes(value: str, *, in_list: bool = False) -> bool:
    if value == "" or value != value.strip():
        return True
    if value[0] in _PLAIN_BAD_START or value.startswith(("- ", "? ", ": ")):
        return True
    if value in ("-", "?", ":", "---", "..."):
        return True
    if ": " in value or value.endswith(":") or " #" in value:
        return True
    if any(ord(char) < 0x20 for char in value):
        return True
    if in_list and any(char in value for char in ",[]"):
        return True
    return bool(_AMBIGUOUS_RE.match(value))


def _emit_scalar(value: str, *, in_list: bool = False) -> str:
    """One scalar in canonical form, round-tripping through the parser."""
    if not _needs_quotes(value, in_list=in_list):
        return value
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value:
        return f'"{value}"'
    raise SkillpackError(
        f"value {value!r} needs quoting but contains both single "
        "and double quotes — refusing to guess a quoting style")


def _emit_field(key: str, value: str | list[str]) -> str:
    if isinstance(value, list):
        items = ", ".join(_emit_scalar(item, in_list=True)
                           for item in value)
        return f"{key}: [{items}]"
    return f"{key}: {_emit_scalar(value)}"


def _ordered_keys(fields: dict) -> list[str]:
    known = [key for key in FIELD_ORDER if key in fields]
    rest = sorted((key for key in fields if key not in FIELD_ORDER),
                  key=lambda key: (key.casefold(), key))
    return known + rest


def _split(text: str) -> tuple[list[str], list[str]]:
    """(frontmatter lines, body lines), delimiters excluded.

    Mirrors the parser's delimiter rule (a line whose stripped
    form is ``---``) so the body kept here is exactly the body the
    parser saw. Raises :class:`FrontmatterError` via the caller
    when there is no well-formed block.
    """
    lines = text.splitlines()
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return lines[1:index], lines[index + 1:]
    raise FrontmatterError("frontmatter block is never closed with '---'")


def _change_kinds(original: str, formatted: str,
                  frontmatter_lines: list[str],
                  body_lines: list[str],
                  fields: dict) -> list[str]:
    """Human-readable categories for what formatting changed."""
    if original == formatted:
        return []
    kinds = []
    keys = []
    for line in frontmatter_lines:
        match = re.match(r"^([^\s:#][^:]*):", line)
        if match:
            keys.append(match.group(1).strip())
    if keys != _ordered_keys(fields):
        kinds.append("frontmatter field order")
    canonical = [_emit_field(key, fields[key])
                 for key in _ordered_keys(fields)]
    if [line.rstrip() for line in frontmatter_lines
            if line.strip()] != canonical \
            and "frontmatter field order" not in kinds:
        kinds.append("frontmatter spacing/quoting/list style")
    elif any(line.strip().startswith("- ") or line.strip() == "-"
             for line in frontmatter_lines):
        kinds.append("frontmatter spacing/quoting/list style")
    if "\r" in original:
        kinds.append("line endings (CRLF to LF)")
    leading_blanks = 0
    for line in body_lines:
        if line.strip():
            break
        leading_blanks += 1
    if any(line.strip() for line in body_lines) and leading_blanks != 1:
        kinds.append("blank line after frontmatter")
    if not original.endswith("\n") or original.endswith("\n\n") \
            or original.endswith("\r\n\r\n"):
        kinds.append("final newline")
    return kinds or ["frontmatter formatting"]


def format_skill_text(text: str) -> str:
    """The canonical form of one ``SKILL.md`` file's text.

    Raises :class:`SkillpackError` when the frontmatter does not
    parse, contains comment lines formatting would drop, or holds
    a value no quoting style can carry (see the module docstring).
    The body is preserved apart from LF endings, the single blank
    line after the frontmatter, and one trailing newline.
    """
    try:
        fields, _body = parse_frontmatter(text)
        frontmatter_lines, body_lines = _split(text)
    except FrontmatterError as exc:
        raise SkillpackError(str(exc)) from exc
    if any(line.strip().startswith("#") for line in frontmatter_lines):
        raise SkillpackError(
            "frontmatter contains comment lines — formatting would "
            "drop them, so the file is left untouched")
    lines = ["---"]
    lines += [_emit_field(key, fields[key])
              for key in _ordered_keys(fields)]
    lines.append("---")
    while body_lines and not body_lines[0].strip():
        body_lines.pop(0)
    while body_lines and not body_lines[-1].strip():
        body_lines.pop()
    if body_lines:
        lines.append("")
        lines += body_lines
    return "\n".join(lines) + "\n"


@dataclass
class SkillFormat:
    """One skill's formatting outcome."""

    name: str
    path: Path
    # "unchanged" | "would-change" | "written" | "error"
    status: str = "unchanged"
    changes: list[str] = field(default_factory=list)
    error: str | None = None
    diff: str = ""
    symlinked: bool = False

    @property
    def changed(self) -> bool:
        return self.status in ("would-change", "written")

    @property
    def skill_file(self) -> Path:
        return self.path / SKILL_FILENAME

    def to_dict(self, *, include_diff: bool = False) -> dict:
        data = {
            "name": self.name,
            "path": str(self.path),
            "skill_file": str(self.skill_file),
            "status": self.status,
            "changed": self.changed,
            "changes": list(self.changes),
            "error": self.error,
        }
        if include_diff:
            data["diff"] = self.diff
        return data


@dataclass
class FormatReport:
    """Formatting outcome for one skill or a whole library."""

    path: Path
    kind: str  # "skill" | "library"
    skills: list[SkillFormat] = field(default_factory=list)
    check: bool = False

    @property
    def any_changes(self) -> bool:
        return any(skill.changed for skill in self.skills)

    @property
    def summary(self) -> dict:
        return {
            "skills": len(self.skills),
            "unchanged": sum(1 for s in self.skills
                             if s.status == "unchanged"),
            "changed": sum(1 for s in self.skills if s.changed),
            "written": sum(1 for s in self.skills
                           if s.status == "written"),
            "errors": sum(1 for s in self.skills
                          if s.status == "error"),
        }

    def to_dict(self, *, include_diff: bool = False) -> dict:
        return {
            "path": str(self.path),
            "kind": self.kind,
            "check": self.check,
            "any_changes": self.any_changes,
            "summary": self.summary,
            "skills": [s.to_dict(include_diff=include_diff)
                       for s in self.skills],
        }


def _format_one(folder: Path, *, write: bool,
                symlinked: bool = False) -> SkillFormat:
    skill_file = folder / SKILL_FILENAME
    try:
        original = skill_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return SkillFormat(name=folder.name, path=folder,
                           status="error", symlinked=symlinked,
                           error=f"could not read {SKILL_FILENAME}: {exc}")
    name = folder.name
    try:
        fields, _ = parse_frontmatter(original)
        name = text_field(fields, "name").strip() or folder.name
        formatted = format_skill_text(original)
    except (SkillpackError, FrontmatterError) as exc:
        return SkillFormat(name=name, path=folder, status="error",
                           symlinked=symlinked, error=str(exc))
    result = SkillFormat(name=name, path=folder, symlinked=symlinked)
    if formatted == original:
        return result
    frontmatter_lines, body_lines = _split(original)
    result.changes = _change_kinds(original, formatted,
                                   frontmatter_lines, body_lines,
                                   fields)
    result.diff = "".join(difflib.unified_diff(
        original.splitlines(keepends=True),
        formatted.splitlines(keepends=True),
        fromfile=f"{folder.name}/{SKILL_FILENAME}",
        tofile=f"{folder.name}/{SKILL_FILENAME} (formatted)"))
    if not write:
        result.status = "would-change"
        return result
    if symlinked:
        result.status = "error"
        result.error = ("skill folder is a symlink — refusing to "
                        "write through a link")
        return result
    if skill_file.is_symlink():
        result.status = "error"
        result.error = (f"{SKILL_FILENAME} is a symlink — refusing "
                        "to write through a link")
        return result
    try:
        skill_file.write_text(formatted, encoding="utf-8", newline="\n")
    except OSError as exc:
        result.status = "error"
        result.error = f"could not write: {exc}"
    else:
        result.status = "written"
    return result


def format_skills(path: str | Path, *, write: bool = True) -> FormatReport:
    """Format the skill or library at *path*.

    With *write* true (the default) changed files are rewritten in
    place; with it false nothing is written and changed skills
    report ``would-change`` — the ``--check`` / ``--diff`` mode.
    Per-skill problems (unparseable frontmatter, comments, symlink
    refusals) are reported on that skill and never stop the rest.
    A missing path, a path that is not a directory, or a library
    with no skill folders raises :class:`SkillpackError`.
    """
    root = Path(path).expanduser()
    if not root.is_dir():
        raise SkillpackError(f"not a directory: {root}")
    if (root / SKILL_FILENAME).is_file():
        return FormatReport(
            path=root, kind="skill", check=not write,
            skills=[_format_one(root, write=write,
                                symlinked=root.is_symlink())])
    folders = [
        child for child in sorted(root.iterdir(), key=lambda p: p.name)
        if not child.name.startswith(".")
        and child.is_dir()
        and (child / SKILL_FILENAME).is_file()
    ]
    if not folders:
        raise SkillpackError(
            f"no {SKILL_FILENAME} in {root} and no skill folders "
            "inside it — pass a skill folder or a library directory")
    skills = [_format_one(child, write=write,
                          symlinked=child.is_symlink())
              for child in folders]
    skills.sort(key=lambda s: (s.name.casefold(), s.name, s.path.name))
    return FormatReport(path=root, kind="library", check=not write,
                        skills=skills)
