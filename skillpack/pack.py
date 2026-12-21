"""Pack skills into ``.skillpack.zip`` archives and unpack them."""

from __future__ import annotations

import hashlib
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .core import DEFAULT_SKILLS_DIR, SkillpackError, install_skill
from .frontmatter import FrontmatterError, parse_frontmatter, text_field
from .validate import validate_skill

ARCHIVE_SUFFIX = ".skillpack.zip"

# Reproducible archives: same skill folder in, byte-identical archive out,
# regardless of file mtimes or filesystem order. Fixed zip epoch (the
# earliest date the zip format can store) and fixed permissions.
_FIXED_DATE = (1980, 1, 1, 0, 0, 0)
_FIXED_MODE = 0o644 << 16
_EXCLUDED_DIRS = {"__pycache__", ".git", ".hg", ".svn"}
_EXCLUDED_FILES = {".DS_Store"}


def _is_packable(relative: Path) -> bool:
    if any(part in _EXCLUDED_DIRS for part in relative.parts):
        return False
    if relative.name in _EXCLUDED_FILES or relative.suffix in {".pyc", ".pyo"}:
        return False
    return True


def archive_sha256(archive: str | Path) -> str:
    """SHA-256 hex digest of an archive file, for sharing/verifying."""
    digest = hashlib.sha256()
    with open(archive, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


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

    files = sorted(
        (f for f in src.rglob("*")
         if f.is_file() and _is_packable(f.relative_to(src))),
        key=lambda f: f.relative_to(src).as_posix(),
    )
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in files:
            arcname = (Path(src.name) / file.relative_to(src)).as_posix()
            info = zipfile.ZipInfo(arcname, date_time=_FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3  # Unix, so external_attr mode is honoured
            info.external_attr = _FIXED_MODE
            zf.writestr(info, file.read_bytes())
    return archive


@dataclass(frozen=True)
class ArchiveInfo:
    """What ``inspect_archive`` learned about a ``.skillpack.zip``."""

    path: Path
    name: str
    description: str
    version: str | None
    author: str | None
    files: tuple[tuple[str, int], ...]  # (arcname, uncompressed size)
    total_size: int
    sha256: str

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "author": self.author,
            "files": [{"name": n, "size": s} for n, s in self.files],
            "total_size": self.total_size,
            "sha256": self.sha256,
        }


def inspect_archive(archive: str | Path) -> ArchiveInfo:
    """Read a ``.skillpack.zip`` without installing it.

    Validates the archive shape (safe paths, exactly one top-level skill
    folder, a parseable ``SKILL.md`` whose name matches the folder) and
    returns the skill's identity, file list, and SHA-256 — so a recipient
    can see exactly what they were sent before installing anything.
    """
    archive_path = Path(archive)
    if not archive_path.is_file():
        raise SkillpackError(f"archive not found: {archive_path}")
    try:
        zf = zipfile.ZipFile(archive_path)
    except zipfile.BadZipFile as exc:
        raise SkillpackError(f"not a zip archive: {archive_path}") from exc
    with zf:
        members = [m for m in _safe_members(zf) if not m.is_dir()]
        top_levels = {Path(m.filename).parts[0] for m in members
                      if m.filename.strip("/")}
        if len(top_levels) != 1:
            raise SkillpackError(
                "archive must contain exactly one top-level skill folder, "
                f"found: {sorted(top_levels) or 'none'}")
        skill_name = top_levels.pop()
        skill_md = f"{skill_name}/SKILL.md"
        if skill_md not in {m.filename for m in members}:
            raise SkillpackError(f"archive has no {skill_md}")
        try:
            fields, _body = parse_frontmatter(
                zf.read(skill_md).decode("utf-8"))
        except (FrontmatterError, UnicodeDecodeError) as exc:
            raise SkillpackError(f"invalid SKILL.md in archive: {exc}") from exc
        if fields.get("name") != skill_name:
            raise SkillpackError(
                f"SKILL.md name {fields.get('name')!r} does not match "
                f"archive folder {skill_name!r}")
        files = tuple(sorted((m.filename, m.file_size) for m in members))
    return ArchiveInfo(
        path=archive_path,
        name=skill_name,
        description=text_field(fields, "description"),
        version=text_field(fields, "version") or None,
        author=text_field(fields, "author") or None,
        files=files,
        total_size=sum(size for _n, size in files),
        sha256=archive_sha256(archive_path),
    )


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
