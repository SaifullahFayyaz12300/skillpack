"""Bump an installed skill's version: ``skillpack bump``.

Editing ``version:`` by hand is two edits that must agree — the
frontmatter in ``SKILL.md`` and the lockfile entry recording the
installed version (plus the recorded SHA-256 of ``SKILL.md``, or
``verify`` would report the bump itself as drift). ``bump_skill``
does both, touching nothing else: only the version line changes,
with its spacing, quoting, trailing comment, and line ending kept,
and the body and every other field preserved byte-for-byte.

``skillpack bump NAME... [major|minor|patch]`` applies the same
step to every named skill (default: patch); ``--set X.Y.Z`` sets an
explicit version on one skill instead — the way to give a version
to a skill that has none (the line is inserted after ``description:``)
or to replace a version bump arithmetic cannot read. ``--set`` may
move a version down (a maintainer correcting a bad release knows
what they are doing) but never to the version already declared:
that is a no-op worth refusing, not reporting as done.

Versions bumped by arithmetic must be strict ``MAJOR.MINOR.PATCH``
numbers. ``validate`` tolerates a pre-release/build suffix
(``1.2.3-beta``) as metadata, but there is no unambiguous "next"
for one, so bump refuses it and points at ``--set``.

Only problems bump itself depends on refuse the bump: a missing or
symlinked folder, no ``SKILL.md``, unparseable frontmatter, or a
missing/unreadable version (without ``--set``). A skill that is
invalid for other reasons (short description, name not matching the
folder) still bumps — fixing its version should not wait on fixing
everything else, and the bump never makes validation worse. An
unrecorded skill (no lockfile entry) bumps fine and stays
unrecorded; a recorded one keeps its source, install time, and pin,
with only the version and the ``SKILL.md`` hash refreshed — other
files' hashes are left alone, so pre-existing drift elsewhere in
the folder still shows up in ``verify`` instead of being blessed.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from .core import DEFAULT_SKILLS_DIR, SkillpackError
from .frontmatter import FrontmatterError, parse_frontmatter
from .lockfile import _write_lock, read_lock
from .validate import SKILL_FILENAME

#: The version components ``bump`` can step, largest first.
BUMP_PARTS = ("major", "minor", "patch")

# Strict numeric MAJOR.MINOR.PATCH — what bump arithmetic (and
# --set) accept. validate's looser check also allows a
# pre-release/build suffix; see the module docstring.
_STRICT_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

# One frontmatter line: indent, the key, spacing, the raw value.
# The line ending is handled separately so it survives untouched.
_FIELD_LINE_RE = re.compile(r"^(?P<prefix>\s*(?P<key>[A-Za-z][\w-]*)\s*:\s*)(?P<value>.*?)\s*$")

# A version value: optional quote, the version token, the matching
# quote, and an optional trailing comment worth preserving.
_VERSION_VALUE_RE = re.compile(
    r"^(?P<quote>['\"]?)(?P<version>[^'\"\s#]+)(?P=quote)"
    r"(?P<suffix>\s+#.*)?$")


@dataclass
class BumpResult:
    """One skill's bump verdict.

    ``status`` is ``bumped`` (arithmetic step), ``set`` (explicit
    ``--set``), or ``failed`` in a batch report (with ``error``
    set). ``old_version`` is None when the skill declared no
    version and ``--set`` inserted one. ``recorded`` says whether a
    lockfile entry was updated to match; ``pinned`` is the pin
    state afterwards (a bump never moves a pin).
    """

    name: str
    status: str
    old_version: str | None = None
    new_version: str | None = None
    part: str | None = None  # "major" | "minor" | "patch" | "set"
    path: Path | None = None
    dry_run: bool = False
    recorded: bool = False
    pinned: bool = False
    detail: str = ""
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status != "failed"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "ok": self.ok,
            "old_version": self.old_version,
            "new_version": self.new_version,
            "part": self.part,
            "path": str(self.path) if self.path else None,
            "dry_run": self.dry_run,
            "recorded": self.recorded,
            "pinned": self.pinned,
            "detail": self.detail,
            "error": self.error,
        }


@dataclass
class BumpReport:
    """Outcome of a batch bump over one skills directory."""

    target: Path
    dry_run: bool = False
    results: list[BumpResult] = field(default_factory=list)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == "failed")

    @property
    def bumped(self) -> int:
        return sum(1 for r in self.results if r.ok)

    @property
    def summary(self) -> dict:
        return {
            "total": len(self.results),
            "bumped": self.bumped,
            "failed": self.failed,
        }

    def to_dict(self) -> dict:
        return {
            "target": str(self.target),
            "dry_run": self.dry_run,
            "count": len(self.results),
            "summary": self.summary,
            "results": [r.to_dict() for r in self.results],
        }


def _parse_strict(version: str) -> tuple[int, int, int] | None:
    match = _STRICT_VERSION_RE.match(version.strip())
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2)),
            int(match.group(3)))


def _format(parts: tuple[int, int, int]) -> str:
    return ".".join(str(part) for part in parts)


def bump_version(version: str, part: str = "patch") -> str:
    """Return *version* stepped by *part* (major/minor/patch).

    Major resets minor and patch, minor resets patch. Raises
    :class:`SkillpackError` for an unknown part or a version that
    is not strict ``MAJOR.MINOR.PATCH`` numbers.
    """
    if part not in BUMP_PARTS:
        raise SkillpackError(
            f"{part!r} is not a version part — use one of: "
            + ", ".join(BUMP_PARTS))
    parsed = _parse_strict(version)
    if parsed is None:
        raise SkillpackError(
            f"version {version!r} is not MAJOR.MINOR.PATCH numbers, "
            "so it cannot be bumped — set an explicit version "
            "instead (`skillpack bump NAME --set X.Y.Z`)")
    major, minor, patch = parsed
    if part == "major":
        return _format((major + 1, 0, 0))
    if part == "minor":
        return _format((major, minor + 1, 0))
    return _format((major, minor, patch + 1))


def _check_name(name: str) -> None:
    if not name or name in {".", ".."} or Path(name).name != name:
        raise SkillpackError(
            f"{name!r} is not a skill name — pass the folder name of "
            "an installed skill, not a path")


def _declared_version(text: str) -> str | None:
    """The version token on the frontmatter ``version:`` line.

    Read from the raw line rather than the parsed fields: the
    frontmatter parser keeps a trailing comment (``version: 1.2.3
    # good``) inside the value, quotes and all, while the line
    itself still plainly declares 1.2.3. Returns None when there is
    no version line or its value is empty; an unrecognizable value
    is returned whole so the caller can refuse it by name.
    """
    in_frontmatter = False
    for line in text.splitlines():
        if line.strip() == "---":
            if in_frontmatter:
                break
            in_frontmatter = True
            continue
        if not in_frontmatter:
            continue
        match = _FIELD_LINE_RE.match(line)
        if match is None or match.group("key") != "version":
            continue
        raw = match.group("value").strip()
        if not raw:
            return None
        value = _VERSION_VALUE_RE.match(raw)
        return value.group("version") if value else raw
    return None


def _rewrite_version(text: str, new_version: str) -> str:
    """Return *text* with the frontmatter ``version:`` set.

    Only that one line changes: spacing, quoting, a trailing
    comment, the line ending, every other field, and the body are
    preserved exactly (CRLF files stay CRLF). When there is no
    version line at all, one is inserted after ``description:``
    (or ``name:``, or as the last frontmatter line) in the file's
    own line-ending style. The caller has already parsed the
    frontmatter, so the block exists and is closed.
    """
    lines = text.splitlines(keepends=True)
    in_frontmatter = False
    insert_at: int | None = None
    insert_ending = "\n"
    for i, line in enumerate(lines):
        if line.strip() == "---":
            if in_frontmatter:
                if insert_at is None:
                    insert_at = i  # last line of the block
                break
            in_frontmatter = True
            continue
        if not in_frontmatter:
            continue
        match = _FIELD_LINE_RE.match(line.rstrip("\r\n"))
        if match is None:
            continue
        ending = line[len(line.rstrip("\r\n")):] or "\n"
        key = match.group("key")
        if key == "version":
            value = _VERSION_VALUE_RE.match(match.group("value"))
            if value is not None:
                rendered = (f"{value.group('quote')}{new_version}"
                            f"{value.group('quote')}"
                            f"{value.group('suffix') or ''}")
            else:  # unrecognizable value shape; replace it whole
                rendered = new_version
            lines[i] = f"{match.group('prefix')}{rendered}{ending}"
            return "".join(lines)
        if key in ("description", "name"):
            # description wins over name; either beats the block end.
            if key == "description" or insert_at is None:
                insert_at = i + 1
                insert_ending = ending
    if insert_at is None:  # parse_frontmatter succeeded; unreachable
        raise SkillpackError(
            f"cannot bump: no frontmatter block found in "
            f"{SKILL_FILENAME}")
    lines.insert(insert_at, f"version: {new_version}{insert_ending}")
    return "".join(lines)


def bump_skill(
    name: str,
    target: str | Path = DEFAULT_SKILLS_DIR,
    part: str | None = None,
    set_version: str | None = None,
    dry_run: bool = False,
) -> BumpResult:
    """Bump the installed skill *name* in *target* to a new version.

    With *part* (``major``/``minor``/``patch``, default patch) the
    declared version is stepped; with *set_version* it is set
    explicitly (inserting the ``version:`` line when the skill has
    none). Passing both is an error. The lockfile entry, when one
    exists, is updated to the new version and the new ``SKILL.md``
    hash so ``verify`` stays clean; source, install time, and pin
    are preserved. With *dry_run* every check runs and the result
    reports the would-be version, but neither ``SKILL.md`` nor the
    lockfile is written.

    Raises :class:`SkillpackError` when the name is a path, the
    folder is missing or a symlink, there is no ``SKILL.md`` (or it
    is a symlink), the frontmatter does not parse, the declared
    version is missing or not strict ``MAJOR.MINOR.PATCH`` (without
    *set_version*), *set_version* is not strict, or *set_version*
    equals the version already declared.
    """
    _check_name(name)
    if part is not None and set_version is not None:
        raise SkillpackError(
            "pass either a version part (major/minor/patch) or an "
            "explicit version to set, not both")
    if part is not None and part not in BUMP_PARTS:
        raise SkillpackError(
            f"{part!r} is not a version part — use one of: "
            + ", ".join(BUMP_PARTS))
    set_parts: tuple[int, int, int] | None = None
    if set_version is not None:
        set_parts = _parse_strict(set_version)
        if set_parts is None:
            raise SkillpackError(
                f"{set_version!r} is not a version to set — use "
                "MAJOR.MINOR.PATCH numbers (e.g. 1.2.0)")

    root = Path(target).expanduser()
    folder = root / name
    if folder.is_symlink():
        raise SkillpackError(
            f"{folder} is a symlink — bump the skill at its real "
            "location so the link target is never edited by mistake")
    if not folder.is_dir():
        raise SkillpackError(f"no installed skill {name!r} in {root}")
    skill_file = folder / SKILL_FILENAME
    if skill_file.is_symlink():
        raise SkillpackError(
            f"{skill_file} is a symlink — refusing to edit through "
            "it; bump the skill at its real location")
    if not skill_file.is_file():
        raise SkillpackError(
            f"{folder} has no {SKILL_FILENAME} — refusing to bump "
            "a folder that is not a skill")

    # Read the lockfile before mutating anything: a corrupt one
    # refuses here, with SKILL.md still untouched.
    entries = read_lock(root)
    entry = entries.get(name)

    try:
        original_bytes = skill_file.read_bytes()
    except OSError as exc:
        raise SkillpackError(f"cannot read {skill_file}: {exc}") from exc
    try:
        # Decode bytes directly: read_text would translate CRLF
        # line endings and the rewrite would not be byte-exact.
        text = original_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillpackError(
            f"{skill_file} is not valid UTF-8 ({exc}) — fix the "
            "encoding first, then bump") from exc
    try:
        parse_frontmatter(text)  # must parse; values read raw below
    except FrontmatterError as exc:
        raise SkillpackError(
            f"cannot bump: {SKILL_FILENAME} frontmatter does not "
            f"parse ({exc}) — fix it first, then bump") from exc

    current = _declared_version(text)
    if set_parts is not None:
        new_version = _format(set_parts)
        effective_part = "set"
        if current is not None:
            current_parts = _parse_strict(current)
            if current_parts == set_parts:
                raise SkillpackError(
                    f"{name!r} is already at version {new_version} "
                    "— setting it again would change nothing")
    else:
        effective_part = part or "patch"
        if current is None:
            raise SkillpackError(
                f"{name!r} declares no version in {SKILL_FILENAME} "
                "frontmatter, so there is nothing to bump — give "
                "it one first (`skillpack bump "
                f"{name} --set 0.1.0`)")
        new_version = bump_version(current, effective_part)

    new_text = _rewrite_version(text, new_version)
    # Sanity: the rewrite must read back as the new version before
    # anything is written.
    try:
        parse_frontmatter(new_text)
    except FrontmatterError as exc:  # pragma: no cover - defensive
        raise SkillpackError(
            f"cannot bump {name!r}: rewritten frontmatter does "
            f"not parse ({exc}) — nothing was changed") from exc
    if _declared_version(new_text) != new_version:
        raise SkillpackError(
            f"cannot bump {name!r}: version line could not be "
            "rewritten cleanly — nothing was changed")

    detail_bits = []
    if current is None:
        detail_bits.append("version line inserted")
    elif (set_parts is not None
          and (_parse_strict(current) or set_parts) > set_parts):
        detail_bits.append("set lower than the previous version")
    if entry is None:
        detail_bits.append("no lockfile entry to update")
    else:
        detail_bits.append("lockfile updated")
        if entry.pinned:
            detail_bits.append("pin kept")
    result = BumpResult(
        name=name,
        status="set" if set_parts is not None else "bumped",
        old_version=current,
        new_version=new_version,
        part=effective_part,
        path=folder,
        dry_run=dry_run,
        recorded=entry is not None,
        pinned=entry.pinned if entry else False,
        detail="; ".join(detail_bits),
    )
    if dry_run:
        return result

    new_bytes = new_text.encode("utf-8")
    try:
        skill_file.write_bytes(new_bytes)
    except OSError as exc:
        raise SkillpackError(
            f"cannot write {skill_file}: {exc}") from exc
    if entry is not None:
        entry.version = new_version
        if entry.files:
            # Refresh only SKILL.md's hash: the bump must not bless
            # pre-existing drift in other files. An empty/None
            # baseline stays that way (verify: no-baseline).
            entry.files = {
                **entry.files,
                SKILL_FILENAME: hashlib.sha256(new_bytes).hexdigest(),
            }
        try:
            _write_lock(root, entries)
        except OSError as exc:
            try:
                skill_file.write_bytes(original_bytes)
            except OSError:
                pass  # best effort; report the lockfile failure
            raise SkillpackError(
                f"bump of {name!r} failed writing the lockfile "
                f"({exc}) — {SKILL_FILENAME} restored, nothing "
                "was bumped") from exc
    return result


def bump_skills(
    names,
    target: str | Path = DEFAULT_SKILLS_DIR,
    part: str | None = None,
    set_version: str | None = None,
    dry_run: bool = False,
) -> BumpReport:
    """Bump every name in *names* by the same step.

    One failure never stops the rest; failures land in the report
    with status ``failed``. *set_version* names one exact version,
    so it only makes sense for a single skill — passing it with
    several names raises :class:`SkillpackError` before anything
    is touched.
    """
    root = Path(target).expanduser()
    # Dedupe, keep order — bumping twice in one batch is one bump.
    unique = list(dict.fromkeys(names))
    if set_version is not None and len(unique) > 1:
        raise SkillpackError(
            "--set names one exact version, so it takes one skill "
            f"at a time — got {len(unique)}: {', '.join(unique)}")
    report = BumpReport(target=root, dry_run=dry_run)
    for name in unique:
        try:
            report.results.append(bump_skill(
                name, root, part=part, set_version=set_version,
                dry_run=dry_run))
        except SkillpackError as exc:
            report.results.append(BumpResult(
                name=name, status="failed", dry_run=dry_run,
                error=str(exc)))
    return report
