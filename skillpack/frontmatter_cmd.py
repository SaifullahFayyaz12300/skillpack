"""View and edit one skill's ``SKILL.md`` frontmatter.

``show`` describes a whole skill and ``fmt`` rewrites frontmatter
into one canonical shape, but neither answers the small questions
scripts and maintainers actually ask: what fields does this skill
declare, and can I set ``author`` (or drop ``version``, or fix a
too-short ``description``) without opening an editor and hoping I
keep the YAML valid? ``frontmatter`` is that command::

    skillpack frontmatter skills/my-skill
    skillpack frontmatter skills/my-skill --set author=Jane
    skillpack frontmatter skills/my-skill --set 'tags=[video, captions]'
    skillpack frontmatter skills/my-skill --unset version --json

With no ``--set``/``--unset`` it only reads: the parsed fields in
file order (lists shown flow-style), plus the frontmatter
validation problems ``validate`` would report — errors and
warnings — so a broken skill can be inspected before fixing it.
Exit 1 when validation errors exist, 0 otherwise.

With edits, the write is surgical, like ``bump``: only the lines
of the fields being set or unset change. Every other field keeps
its spelling, quoting, and position, comment and blank lines
outside an edited field's block survive, and everything from the
closing ``---`` onward — the body — is preserved byte for byte,
line endings included. A new field is appended after the last
existing one; setting a field replaces its line (and its ``-``
block-list items, plus any comment lines interleaved in that
block) with one canonical ``key: value`` line. Known fields
(``name``, ``description``, ``version``, ``author``, ``tags``)
and custom fields are both welcome; a custom field earns the
same unknown-field warning ``validate`` gives, never a refusal.

Safety rules, all checked before anything is written:

- ``PATH`` is a skill folder or its ``SKILL.md`` file. A missing
  path, a folder without ``SKILL.md``, a file not named
  ``SKILL.md``, a symlinked path/folder/``SKILL.md``, non-UTF-8
  content, or frontmatter that does not parse is refused.
- Keys are letters, digits, ``-`` and ``_``, starting with a
  letter. Values are one line (no control characters); a value
  written ``[a, b]`` is a list, anything else a scalar. Setting
  the same key twice, or setting and unsetting one key, is
  refused, as is unsetting a field that is not there (a typo
  must not silently succeed).
- The edited result is validated first — the frontmatter rules
  of ``validate``: ``name`` present and matching the folder,
  ``description`` present and long enough, ``tags`` a list of
  non-empty tags, no list where a scalar belongs. An edit whose
  result would be invalid is refused with the reasons and the
  file is left untouched, so ``--unset name`` or a too-short
  description can never land. Warnings (unknown field, odd tag,
  unversioned ``version``) are reported but do not block. Body
  problems (broken links, empty body) are ``validate``'s job,
  not this command's, and never block a frontmatter fix.
- The rewritten text must read back as exactly the intended
  fields before it is written, and the write itself is atomic
  (temporary file in the same folder, then rename, keeping the
  file's permissions). Setting a field to the value it already
  has changes nothing and writes nothing.
"""

from __future__ import annotations

import os
import re
import stat
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError
from .fmt import _emit_field
from .frontmatter import FrontmatterError, _parse_value, parse_frontmatter
from .validate import (KNOWN_FIELDS, MAX_DESCRIPTION_LENGTH,
                       MIN_DESCRIPTION_LENGTH, NAME_RE, SKILL_FILENAME,
                       ValidationResult, _VERSION_RE, _check_tags, _scalar)

#: Frontmatter keys this command will write: a letter, then
#: letters, digits, hyphens, and underscores (``author``,
#: ``x-custom``). The parser accepts odder keys already in a
#: file; they can be viewed and unset, just not created here.
_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")


@dataclass
class FrontmatterReport:
    """One skill's frontmatter, viewed or after an edit."""

    path: str  # PATH as given
    skill_file: str  # the SKILL.md that was read (or written)
    fields: dict[str, str | list[str]] = field(default_factory=dict)
    changed: bool = False  # an edit was written
    # Fields actually changed by the edit (a --set to the value
    # already declared is not listed); empty for a plain view.
    set_keys: list[str] = field(default_factory=list)
    unset_keys: list[str] = field(default_factory=list)
    # Frontmatter validation problems, validate's wording. After
    # a successful edit errors is always empty (invalid results
    # are refused before writing); a view reports what is there.
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    note: str = ""  # e.g. why an edit changed nothing

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "skill_file": self.skill_file,
            "fields": {key: list(value) if isinstance(value, list)
                       else value
                       for key, value in self.fields.items()},
            "changed": self.changed,
            "set": list(self.set_keys),
            "unset": list(self.unset_keys),
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "note": self.note,
        }


def parse_frontmatter_value(raw: str) -> str | list[str]:
    """One ``--set KEY=VALUE`` value: ``[a, b]`` is a list.

    Anything else is a scalar, with one layer of surrounding
    quotes removed, exactly as the frontmatter parser reads it
    back from the file. A value starting with ``[`` but not
    ending with ``]`` raises :class:`SkillpackError` rather
    than guessing whether a list or a literal was meant.
    """
    if not isinstance(raw, str):
        raise SkillpackError(f"frontmatter value must be a string, "
                             f"got {raw!r}")
    stripped = raw.strip()
    if stripped.startswith("[") and not stripped.endswith("]"):
        raise SkillpackError(
            f"value {raw!r} starts with '[' but is not a closed "
            "list — write a list as [a, b], or quote the value "
            "to keep it a scalar")
    try:
        return _parse_value(raw, 0)
    except FrontmatterError as exc:  # pragma: no cover - guarded above
        raise SkillpackError(f"bad frontmatter value {raw!r}: {exc}") \
            from exc


def _check_key(key: object) -> str:
    if not isinstance(key, str) or not _KEY_RE.match(key):
        raise SkillpackError(
            f"bad frontmatter key {key!r} — use letters, digits, "
            "'-' and '_', starting with a letter (e.g. 'author', "
            "'x-custom')")
    return key


def _check_value(key: str, value: object) -> str | list[str]:
    items = value if isinstance(value, list) else [value]
    for item in items:
        if not isinstance(item, str):
            raise SkillpackError(
                f"value for {key!r} must be a string or a list of "
                f"strings, got {value!r}")
        if any(ord(char) < 0x20 or ord(char) == 0x7F for char in item):
            raise SkillpackError(
                f"value for {key!r} contains control characters — "
                "frontmatter values fit on one line")
    return list(value) if isinstance(value, list) else value  # type: ignore[return-value]


def _resolve(path: str | Path) -> tuple[Path, Path]:
    """(skill folder, SKILL.md) for *path*, refusing symlinks."""
    root = Path(path).expanduser()
    if root.is_symlink():
        raise SkillpackError(
            f"{path} is a symlink — refusing to follow it; pass "
            "the skill at its real location")
    if root.is_dir():
        skill_file = root / SKILL_FILENAME
        if skill_file.is_symlink():
            raise SkillpackError(
                f"{skill_file} is a symlink — refusing to follow "
                "it; pass the skill at its real location")
        if not skill_file.is_file():
            raise SkillpackError(
                f"no {SKILL_FILENAME} in {path} — pass a skill "
                f"folder or its {SKILL_FILENAME} file")
        return root, skill_file
    if root.is_file():
        if root.name != SKILL_FILENAME:
            raise SkillpackError(
                f"not a {SKILL_FILENAME} file: {path} — pass a "
                f"skill folder or its {SKILL_FILENAME} file")
        if root.parent.is_symlink():
            raise SkillpackError(
                f"{root.parent} is a symlink — refusing to follow "
                "it; pass the skill at its real location")
        return root.parent, root
    raise SkillpackError(f"no such file or directory: {path}")


def _load(path: str | Path) -> tuple[Path, Path, str,
                                     dict[str, str | list[str]]]:
    """Resolve, read, and parse; refuse anything unreadable."""
    folder, skill_file = _resolve(path)
    try:
        raw = skill_file.read_bytes()
    except OSError as exc:
        raise SkillpackError(f"cannot read {skill_file}: {exc}") from exc
    try:
        # Decode bytes directly: read_text would translate CRLF
        # line endings and an edit would not be byte-exact.
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillpackError(
            f"{skill_file} is not valid UTF-8 ({exc}) — fix the "
            "encoding first") from exc
    try:
        fields, _body = parse_frontmatter(text)
    except FrontmatterError as exc:
        raise SkillpackError(
            f"{skill_file} frontmatter does not parse ({exc}) — "
            "fix it first, then view or edit it here") from exc
    return folder, skill_file, text, fields


def _validate_fields(
        fields: dict[str, str | list[str]],
        folder_name: str) -> tuple[list[str], list[str]]:
    """Frontmatter (errors, warnings), mirroring ``validate``.

    Same rules and wording as :func:`skillpack.validate.validate_skill`
    for everything inside the frontmatter block; body checks
    (empty body, broken links) are deliberately left out.
    """
    result = ValidationResult(path=Path(folder_name))

    name = _scalar(fields, "name", result)
    if not name and not isinstance(fields.get("name"), list):
        result.errors.append("frontmatter is missing a 'name' field")
    else:
        if name != folder_name:
            result.errors.append(
                f"name {name!r} does not match folder name "
                f"{folder_name!r}")
        if not NAME_RE.match(name):
            result.warnings.append(
                f"name {name!r} is not portable — use lowercase "
                "letters, digits, and single hyphens, starting "
                "with a letter (e.g. 'video-captions')")

    description = _scalar(fields, "description", result)
    if not description and not isinstance(fields.get("description"), list):
        result.errors.append(
            "frontmatter is missing a 'description' field")
    elif len(description) < MIN_DESCRIPTION_LENGTH:
        result.errors.append(
            f"description is too short ({len(description)} chars, "
            f"minimum {MIN_DESCRIPTION_LENGTH}) — say when the "
            "skill should be used")
    else:
        if "TODO" in description:
            result.warnings.append(
                "description still contains TODO — replace the "
                "scaffold placeholder with what the skill does and "
                "when to use it")
        if len(description) > MAX_DESCRIPTION_LENGTH:
            result.warnings.append(
                f"description is {len(description)} chars — over "
                f"{MAX_DESCRIPTION_LENGTH} it stops working as a "
                "matching signal; move detail into the body")
        if description == description.upper() and \
                any(char.isalpha() for char in description):
            result.warnings.append(
                "description is ALL CAPS — write it as a plain "
                "sentence")

    for key in sorted(fields):
        if key not in KNOWN_FIELDS:
            result.warnings.append(
                f"unknown frontmatter field {key!r} — known fields "
                "are " + ", ".join(sorted(KNOWN_FIELDS)))

    version = _scalar(fields, "version", result)
    if version and not _VERSION_RE.match(version):
        result.warnings.append(
            f"version {version!r} is not MAJOR.MINOR.PATCH "
            "(e.g. 1.2.0) — tools may not be able to compare it")

    author = _scalar(fields, "author", result)
    if not author and fields.get("author") == "":
        result.warnings.append("frontmatter 'author' field is empty")

    _check_tags(fields, result)
    return result.errors, result.warnings


def read_frontmatter(path: str | Path) -> FrontmatterReport:
    """The parsed frontmatter of the skill at *path*; read-only.

    *path* is a skill folder or its ``SKILL.md`` file. The
    report carries the fields in file order plus frontmatter
    validation errors and warnings (``validate``'s rules and
    wording, body checks excluded) — viewing a skill that
    fails validation still shows its fields. A missing path, a
    symlinked path/folder/``SKILL.md``, non-UTF-8 content, or
    frontmatter that does not parse raises
    :class:`SkillpackError`. Nothing is written.
    """
    folder, skill_file, _text, fields = _load(path)
    errors, warnings = _validate_fields(fields, folder.name)
    return FrontmatterReport(
        path=str(path), skill_file=str(skill_file), fields=fields,
        errors=errors, warnings=warnings)


def _entry_spans(lines: list[str]) -> tuple[int, dict[str, tuple[int, int]]]:
    """(closing-delimiter index, {key: (start, end)} line spans).

    *lines* is the whole file split with endings kept, already
    known to parse. A field's span is its ``key:`` line plus
    its block-list item lines and any blank/comment lines
    interleaved between them; blank and comment lines elsewhere
    belong to no field and are never touched.
    """
    closing = next(index for index in range(1, len(lines))
                   if lines[index].strip() == "---")
    spans: dict[str, tuple[int, int]] = {}
    current: str | None = None
    for index in range(1, closing):
        stripped = lines[index].strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped == "-" or stripped.startswith("- "):
            if current is not None:
                spans[current] = (spans[current][0], index + 1)
            continue
        key = lines[index].partition(":")[0].strip()
        spans[key] = (index, index + 1)
        current = key
    return closing, spans


def _ending(line: str) -> str:
    if line.endswith("\r\n"):
        return "\r\n"
    return "\n" if line.endswith("\n") else ""


def _indent(line: str) -> str:
    return line[:len(line) - len(line.lstrip(" \t"))]


def _write_atomic(skill_file: Path, text: str) -> None:
    """Replace *skill_file* with *text*, keeping its permissions."""
    try:
        mode = stat.S_IMODE(skill_file.stat().st_mode)
        handle, tmp_name = tempfile.mkstemp(
            dir=skill_file.parent,
            prefix=f".{skill_file.name}.", suffix=".tmp")
        try:
            with os.fdopen(handle, "wb") as tmp:
                tmp.write(text.encode("utf-8"))
            os.chmod(tmp_name, mode)
            os.replace(tmp_name, skill_file)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise SkillpackError(
            f"could not write {skill_file}: {exc}") from exc


def edit_frontmatter(
        path: str | Path,
        set_values: Mapping[str, str | list[str]] | None = None,
        unset_keys: Iterable[str] = ()) -> FrontmatterReport:
    """Set and/or unset frontmatter fields of the skill at *path*.

    *set_values* maps field names to a scalar or list of
    scalars; *unset_keys* names fields to remove. Known and
    custom fields are both allowed. Only the edited fields'
    lines change — other fields, comments, and the body survive
    byte for byte — and the write is atomic. The result is
    validated before writing: an edit that would leave the
    frontmatter invalid (missing/mismatched ``name``, missing
    or too-short ``description``, malformed ``tags``, a list
    where a scalar belongs) is refused and nothing is written;
    warnings are reported on the returned report. Setting a
    field to its current value is a no-op that writes nothing.

    Raises :class:`SkillpackError` for a missing/symlinked/
    unparseable skill (as :func:`read_frontmatter`), a bad key
    or value, setting and unsetting the same key, unsetting a
    field that is not there, no edits at all, or an invalid
    result.
    """
    if set_values is not None and not isinstance(set_values, Mapping):
        raise SkillpackError(
            "set_values must be a mapping of key to value, got "
            f"{set_values!r}")
    sets = {_check_key(key): _check_value(key, value)
            for key, value in (set_values or {}).items()}
    unsets: list[str] = []
    for key in unset_keys:
        _check_key(key)
        if key in unsets:
            raise SkillpackError(f"field {key!r} is unset twice")
        unsets.append(key)
    conflict = [key for key in unsets if key in sets]
    if conflict:
        raise SkillpackError(
            "field(s) both set and unset: "
            + ", ".join(repr(key) for key in conflict)
            + " — pick one")
    if not sets and not unsets:
        raise SkillpackError(
            "nothing to edit — pass set_values and/or unset_keys "
            "(--set KEY=VALUE / --unset KEY)")

    folder, skill_file, text, fields = _load(path)
    missing = [key for key in unsets if key not in fields]
    if missing:
        raise SkillpackError(
            "cannot unset field(s) that are not there: "
            + ", ".join(repr(key) for key in missing)
            + f" ({skill_file} declares: "
            + (", ".join(fields) or "no fields") + ")")

    new_fields = dict(fields)
    for key in unsets:
        del new_fields[key]
    new_fields.update(sets)
    effective_sets = [key for key, value in sets.items()
                      if fields.get(key) != value
                      or key not in fields]
    if not effective_sets and not unsets:
        errors, warnings = _validate_fields(fields, folder.name)
        return FrontmatterReport(
            path=str(path), skill_file=str(skill_file),
            fields=fields, errors=errors, warnings=warnings,
            note="already set as given — nothing changed")

    errors, warnings = _validate_fields(new_fields, folder.name)
    if errors:
        raise SkillpackError(
            f"refusing to edit {skill_file}: the result would be "
            "invalid — " + "; ".join(errors)
            + " — nothing was changed")

    lines = text.splitlines(keepends=True)
    closing, spans = _entry_spans(lines)
    suffix = "".join(lines[closing:])
    default_ending = _ending(lines[0]) or "\n"
    last_end = max((end for _start, end in spans.values()), default=1)
    last_indent = ""
    if spans:
        last_key = max(spans, key=lambda key: spans[key][0])
        last_indent = _indent(lines[spans[last_key][0]])

    # (start, end, replacement lines) over the original indexing,
    # applied back to front so earlier spans stay valid.
    edits: list[tuple[int, int, list[str]]] = []
    for key in unsets:
        start, end = spans[key]
        edits.append((start, end, []))
    inserted: list[str] = []
    for key in effective_sets:
        if key in spans:
            start, end = spans[key]
            edits.append((start, end, [
                _indent(lines[start]) + _emit_field(key, sets[key])
                + (_ending(lines[start]) or default_ending)]))
        else:
            inserted.append(last_indent + _emit_field(key, sets[key])
                            + default_ending)
    if inserted:
        edits.append((last_end, last_end, inserted))
    for start, end, replacement in sorted(
            edits, key=lambda edit: edit[0], reverse=True):
        lines[start:end] = replacement
    new_text = "".join(lines)

    # The rewrite must read back as exactly the intended fields,
    # body untouched, before anything is written.
    try:
        reread, _body = parse_frontmatter(new_text)
    except FrontmatterError as exc:  # pragma: no cover - defensive
        raise SkillpackError(
            f"refusing to edit {skill_file}: rewritten "
            f"frontmatter does not parse ({exc}) — nothing was "
            "changed") from exc
    if reread != new_fields or not new_text.endswith(suffix):
        raise SkillpackError(  # pragma: no cover - defensive
            f"refusing to edit {skill_file}: rewritten "
            "frontmatter does not read back as intended — "
            "nothing was changed")

    _write_atomic(skill_file, new_text)
    return FrontmatterReport(
        path=str(path), skill_file=str(skill_file),
        fields=new_fields, changed=True,
        set_keys=effective_sets, unset_keys=unsets,
        warnings=warnings)


def render_frontmatter(report: FrontmatterReport) -> str:
    """The report as text: header, one line per field, problems."""
    header = (f"{report.skill_file} frontmatter: "
              f"{len(report.fields)} field(s)")
    if report.changed:
        bits = []
        if report.set_keys:
            bits.append("set " + ", ".join(report.set_keys))
        if report.unset_keys:
            bits.append("unset " + ", ".join(report.unset_keys))
        header += " (updated: " + "; ".join(bits) + ")"
    elif report.note:
        header += f" ({report.note})"
    lines = [header]
    if not report.fields:
        lines.append("  (no fields)")
    for key, value in report.fields.items():
        try:
            lines.append("  " + _emit_field(key, value))
        except SkillpackError:
            # A value already in the file that no quoting style
            # can carry (both quote kinds): show it raw rather
            # than failing the view.
            lines.append(f"  {key}: {value!r}")
    lines += [f"  error: {error}" for error in report.errors]
    lines += [f"  warning: {warning}" for warning in report.warnings]
    return "\n".join(lines) + "\n"
