"""Rename an installed skill: folder, frontmatter, and lockfile together.

Renaming by hand is three edits that must agree — the folder name, the
``name:`` field in ``SKILL.md`` frontmatter (validation requires them
to match), and the lockfile entry that records where the skill came
from (so ``update`` keeps working under the new name). Doing only one
or two leaves a broken or unrecorded skill. ``rename_skill`` does all
three, refusing anything that is not plainly an installed skill, and
rolls the folder back if a later step fails.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .core import DEFAULT_SKILLS_DIR, SkillpackError
from .frontmatter import FrontmatterError, parse_frontmatter, text_field
from .lockfile import LockEntry, read_lock, rename_install
from .validate import NAME_RE, SKILL_FILENAME

# One frontmatter line: indent, the name key, spacing, the raw value,
# and the line ending (kept so the rewrite touches nothing else).
_NAME_LINE_RE = re.compile(
    r"^(?P<prefix>\s*name\s*:\s*)(?P<value>.*?)(?P<ending>\r\n|\n|\r)?$")


@dataclass
class RenameResult:
    """Outcome of :func:`rename_skill` (also the dry-run report)."""

    old_name: str
    new_name: str
    old_path: Path
    new_path: Path
    dry_run: bool = False
    # The lockfile entry carried over, or None when the skill was
    # never recorded (renaming still works; it stays unrecorded).
    lock_entry: LockEntry | None = None

    @property
    def recorded(self) -> bool:
        return self.lock_entry is not None

    @property
    def source(self) -> str | None:
        return self.lock_entry.source if self.lock_entry else None

    def to_dict(self) -> dict:
        return {
            "old_name": self.old_name,
            "new_name": self.new_name,
            "old_path": str(self.old_path),
            "new_path": str(self.new_path),
            "renamed": not self.dry_run,
            "dry_run": self.dry_run,
            "recorded": self.recorded,
            "source": self.source,
            "version": self.lock_entry.version if self.lock_entry else None,
            "installed_at": (self.lock_entry.installed_at
                             if self.lock_entry else None),
        }


def _rewrite_name(text: str, new_name: str) -> str:
    """Return *text* with the frontmatter ``name:`` set to *new_name*.

    Only that one line changes: quoting style, spacing, line ending,
    every other field, and the body are preserved exactly. Raises
    :class:`SkillpackError` when there is no usable frontmatter name
    to rewrite — renaming then would leave folder and frontmatter
    disagreeing, which is the breakage this command exists to avoid.
    """
    try:
        fields, _body = parse_frontmatter(text)
    except FrontmatterError as exc:
        raise SkillpackError(
            f"cannot rename: {SKILL_FILENAME} frontmatter does not "
            f"parse ({exc}) — fix it first, then rename") from exc
    if not text_field(fields, "name").strip():
        raise SkillpackError(
            f"cannot rename: {SKILL_FILENAME} frontmatter has no "
            "'name' field to rewrite — add one matching the folder "
            "name first, then rename")
    lines = text.splitlines(keepends=True)
    in_frontmatter = False
    for i, line in enumerate(lines):
        if line.strip() == "---":
            if in_frontmatter:
                break
            in_frontmatter = True
            continue
        if not in_frontmatter:
            continue
        match = _NAME_LINE_RE.match(line.rstrip("\r\n"))
        if match is None:
            continue
        value = match.group("value").strip()
        quote = value[0] if len(value) >= 2 and value[0] == value[-1] \
            and value[0] in ("'", '"') else ""
        ending = line[len(line.rstrip("\r\n")):]
        lines[i] = (f"{match.group('prefix')}{quote}{new_name}{quote}"
                    f"{ending}")
        return "".join(lines)
    # parse_frontmatter found a name, so the line exists; unreachable
    # unless the two parsers disagree about the block.
    raise SkillpackError(
        f"cannot rename: no 'name:' line found in {SKILL_FILENAME} "
        "frontmatter")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def rename_skill(
    old_name: str,
    new_name: str,
    target_dir: str | Path = DEFAULT_SKILLS_DIR,
    dry_run: bool = False,
) -> RenameResult:
    """Rename the installed skill *old_name* to *new_name*.

    The folder is renamed, the ``name:`` field in its ``SKILL.md``
    frontmatter is rewritten to match (everything else in the file is
    preserved, quoting included), and its lockfile entry moves to the
    new name keeping the recorded source, version, and install time —
    so ``update`` still finds it. An unrecorded skill (no lockfile
    entry) renames fine and stays unrecorded.

    Refusals, mirroring ``remove_skill``: *old_name* must be a plain
    folder name (no paths), the folder must exist directly inside
    *target_dir*, must not be a symlink, and must contain a
    ``SKILL.md`` whose frontmatter parses with a ``name`` field.
    *new_name* must be a portable skill name (lowercase letters,
    digits, single hyphens, starting with a letter — the same rule
    ``validate`` warns about) and must not already be taken by a
    folder or a lockfile entry. With *dry_run*, every check still
    runs but nothing on disk changes. If the frontmatter rewrite or
    the lockfile move fails after the folder has moved, the folder
    (and frontmatter, if already rewritten) is put back before the
    error is raised.
    """
    if not old_name or old_name in {".", ".."} \
            or Path(old_name).name != old_name:
        raise SkillpackError(
            f"{old_name!r} is not a skill name — pass the folder name "
            "of an installed skill, not a path")
    if not NAME_RE.match(new_name or ""):
        raise SkillpackError(
            f"{new_name!r} is not a portable skill name — use "
            "lowercase letters, digits, and single hyphens, starting "
            "with a letter (e.g. 'video-captions')")
    if new_name == old_name:
        raise SkillpackError(f"{old_name!r} is already named that")

    root = Path(target_dir).expanduser()
    old_path = root / old_name
    new_path = root / new_name
    if old_path.is_symlink():
        raise SkillpackError(
            f"{old_path} is a symlink — rename the link yourself so "
            "the target it points at is never moved by mistake")
    if not old_path.is_dir():
        raise SkillpackError(f"no installed skill {old_name!r} in {root}")
    skill_file = old_path / SKILL_FILENAME
    if not skill_file.is_file():
        raise SkillpackError(
            f"{old_path} has no {SKILL_FILENAME} — refusing to rename "
            "a folder that is not a skill")
    if new_path.is_symlink() or new_path.exists():
        raise SkillpackError(
            f"{new_path} already exists — pick a name that is not "
            "taken, or remove that skill first")
    lock = read_lock(root)
    if new_name in lock:
        raise SkillpackError(
            f"{new_name!r} is already in the lockfile (recorded from "
            f"{lock[new_name].source}) — pick a name that is not "
            "taken, or remove that entry first")

    # Preflight the rewrite before moving anything: a SKILL.md whose
    # name cannot be rewritten refuses here, with nothing changed.
    try:
        original_text = skill_file.read_text(encoding="utf-8")
    except OSError as exc:
        raise SkillpackError(f"cannot read {skill_file}: {exc}") from exc
    new_text = _rewrite_name(original_text, new_name)

    entry = lock.get(old_name)
    result = RenameResult(
        old_name=old_name, new_name=new_name,
        old_path=old_path, new_path=new_path,
        dry_run=dry_run,
        lock_entry=(LockEntry(name=new_name, source=entry.source,
                              version=entry.version,
                              installed_at=entry.installed_at,
                              pinned=entry.pinned,
                              pinned_version=entry.pinned_version,
                              pinned_at=entry.pinned_at)
                    if entry else None),
    )
    if dry_run:
        return result

    try:
        old_path.rename(new_path)
    except OSError as exc:
        raise SkillpackError(
            f"cannot rename {old_path} to {new_path}: {exc}") from exc
    try:
        _write_text(new_path / SKILL_FILENAME, new_text)
        if entry is not None:
            result.lock_entry = rename_install(root, old_name, new_name)
    except (OSError, SkillpackError) as exc:
        # Roll back: restore the original frontmatter if it was
        # already rewritten, then move the folder home, so a failed
        # rename leaves the library exactly as it was.
        problems = []
        try:
            _write_text(new_path / SKILL_FILENAME, original_text)
        except OSError:
            pass  # best effort; the folder rename back matters most
        try:
            new_path.rename(old_path)
        except OSError as rollback_exc:
            problems.append(
                f"and rolling back failed too ({rollback_exc}) — the "
                f"skill is at {new_path}, rename it back by hand")
        detail = f" {problems[0]}" if problems else \
            " — rolled back, nothing was renamed"
        raise SkillpackError(
            f"rename of {old_name!r} to {new_name!r} failed: {exc}"
            f"{detail}") from exc
    return result
