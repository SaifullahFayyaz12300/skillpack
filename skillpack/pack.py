"""Pack skills into ``.skillpack.zip`` archives and unpack them."""

from __future__ import annotations

import zipfile
from pathlib import Path

from .core import DEFAULT_SKILLS_DIR, SkillpackError, install_skill
from .validate import validate_skill

ARCHIVE_SUFFIX = ".skillpack.zip"


def pack_skill(source: str | Path, output: str | Path | None = None) -> Path:
    """Zip the skill folder *source* into a ``.skillpack.zip`` archive.

    The skill is validated first; invalid skills are refused. The archive
    contains the skill folder as its single top-level entry. Returns the
    archive path.
    """
    src = Path(source)
    result = validate_skill(src)
    if not result.ok:
        problems = "; ".join(result.errors)
        raise SkillpackError(f"refusing to pack invalid skill {src}: {problems}")

    archive = Path(output) if output else Path(f"{src.name}{ARCHIVE_SUFFIX}")
    if archive.exists():
        raise SkillpackError(f"refusing to overwrite existing archive: {archive}")

    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(src.rglob("*")):
            if file.is_file():
                zf.write(file, Path(src.name) / file.relative_to(src))
    return archive


def _safe_members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """Return archive members, rejecting absolute or traversing paths."""
    members = zf.infolist()
    for member in members:
        parts = Path(member.filename).parts
        if Path(member.filename).is_absolute() or ".." in parts:
            raise SkillpackError(f"unsafe path in archive: {member.filename!r}")
    return members


def unpack_skill(
    archive: str | Path,
    target_dir: str | Path = DEFAULT_SKILLS_DIR,
    force: bool = False,
) -> Path:
    """Install a skill from a ``.skillpack.zip`` *archive* into *target_dir*.

    The archive must contain exactly one top-level skill folder. The skill
    is validated after extraction; on failure nothing is left installed.
    Refuses to overwrite an existing skill unless *force* is true.
    Returns the installed folder path.
    """
    archive_path = Path(archive)
    if not archive_path.is_file():
        raise SkillpackError(f"archive not found: {archive_path}")

    dest_root = Path(target_dir).expanduser()
    dest_root.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(archive_path) as zf:
        members = _safe_members(zf)
        top_levels = {Path(m.filename).parts[0] for m in members if m.filename.strip("/")}
        if len(top_levels) != 1:
            raise SkillpackError(
                "archive must contain exactly one top-level skill folder, "
                f"found: {sorted(top_levels) or 'none'}"
            )
        skill_name = top_levels.pop()
        dest = dest_root / skill_name
        if dest.exists() and not force:
            raise SkillpackError(f"{dest} already exists — pass --force to overwrite")
        # Extract into a staging area first so a bad archive cannot clobber
        # an existing install before validation. The extracted folder keeps
        # the skill's real name so validation (name == folder) works.
        import tempfile

        with tempfile.TemporaryDirectory(dir=dest_root) as tmp:
            extracted = Path(tmp) / skill_name
            extracted.mkdir()
            for member in members:
                rel = Path(member.filename).relative_to(skill_name)
                target = extracted / rel
                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(member.filename))
            # install_skill validates and handles the force/overwrite rules.
            return install_skill(extracted, dest_root, force=force)
