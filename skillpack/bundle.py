"""Export/import a whole skills directory as one deterministic zip.

``pack`` shares one skill; a bundle backs up (or moves) the whole
library: every valid skill folder in a directory, the install lockfile
entries for those skills, and an embedded manifest naming each skill
with its version and recorded source. Export is reproducible — sorted
entries, fixed timestamps and permissions, caches excluded — so the
same directory always exports to identical bytes and a checksum means
something.

Import is the paranoid direction. The archive is checked before
anything is installed: absolute/traversing/backslash paths, symlinks,
duplicate entries, unknown top-level files, and a manifest that does
not match the folders inside are all refused. Every skill is extracted
to a staging area and validated first, and existing skills are never
overwritten unless *force* is true — a bad or conflicting bundle
installs nothing at all. Lockfile entries for the imported skills are
restored (merged with entries already in the target), so ``update``
keeps working on the new machine.
"""

from __future__ import annotations

import json
import re
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .core import DEFAULT_SKILLS_DIR, SkillpackError, install_skill
from .lockfile import LOCK_FILENAME, LOCK_FORMAT, LockEntry, _write_lock, read_lock
from .pack import archive_sha256
from .validate import validate_skill

MANIFEST_FILENAME = "skillpack-bundle.json"
BUNDLE_FORMAT = 1

# Same reproducible-archive conventions as pack.py.
_FIXED_DATE = (1980, 1, 1, 0, 0, 0)
_FIXED_MODE = 0o644 << 16
_EXCLUDED_DIRS = {"__pycache__", ".git", ".hg", ".svn", ".pytest_cache"}
_EXCLUDED_FILES = {".DS_Store"}
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _is_bundleable(relative: Path) -> bool:
    if any(part in _EXCLUDED_DIRS for part in relative.parts):
        return False
    if relative.name in _EXCLUDED_FILES or relative.suffix in {".pyc", ".pyo"}:
        return False
    return True


@dataclass(frozen=True)
class BundleSkill:
    """One skill recorded in a bundle manifest."""

    name: str
    version: str | None = None
    source: str | None = None

    def to_dict(self) -> dict:
        return {"name": self.name, "version": self.version,
                "source": self.source}


@dataclass(frozen=True)
class ExportResult:
    archive: Path
    directory: Path
    skills: tuple[BundleSkill, ...]
    skipped: tuple[dict, ...]  # {"name": folder, "errors": [...]}
    lockfile_included: bool
    sha256: str

    def to_dict(self) -> dict:
        return {
            "archive": str(self.archive),
            "directory": str(self.directory),
            "skills": [s.to_dict() for s in self.skills],
            "skipped": [dict(s) for s in self.skipped],
            "lockfile_included": self.lockfile_included,
            "sha256": self.sha256,
        }


@dataclass(frozen=True)
class ImportResult:
    archive: Path
    target: Path
    skills: tuple[BundleSkill, ...]
    installed: tuple[Path, ...]
    lockfile_restored: tuple[str, ...]  # skill names with a restored entry

    def to_dict(self) -> dict:
        return {
            "archive": str(self.archive),
            "target": str(self.target),
            "skills": [s.to_dict() for s in self.skills],
            "installed": [str(p) for p in self.installed],
            "lockfile_restored": list(self.lockfile_restored),
        }


def _write_entry(zf: zipfile.ZipFile, arcname: str, data: bytes) -> None:
    info = zipfile.ZipInfo(arcname, date_time=_FIXED_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3  # Unix, so external_attr mode is honoured
    info.external_attr = _FIXED_MODE
    zf.writestr(info, data)


def export_bundle(
    archive: str | Path,
    directory: str | Path = DEFAULT_SKILLS_DIR,
) -> ExportResult:
    """Zip every valid skill in *directory* into *archive*.

    Invalid folders (no/broken ``SKILL.md``, symlinked skill folders)
    are skipped and reported in the result, never silently dropped;
    plain files and cache/VCS folders are ignored. The lockfile, when
    present, is included with only the exported skills' entries. A
    directory with no valid skills, a corrupt lockfile, an archive path
    inside the skills directory, or an existing archive file is refused.
    """
    root = Path(directory).expanduser()
    if not root.is_dir():
        raise SkillpackError(f"not a directory: {root}")
    archive_path = Path(archive).expanduser()
    if archive_path.exists() or archive_path.is_symlink():
        raise SkillpackError(
            f"refusing to overwrite existing archive: {archive_path}")
    try:
        archive_path.resolve().relative_to(root.resolve())
    except ValueError:
        pass
    else:
        raise SkillpackError(
            f"archive {archive_path} is inside the skills directory "
            f"{root} — export to a path outside it")

    lock = read_lock(root)  # corrupt lockfile fails loudly, before writing
    lockfile_present = (root / LOCK_FILENAME).is_file()

    skills: list[BundleSkill] = []
    skipped: list[dict] = []
    entries: list[tuple[str, bytes]] = []  # (arcname, data), sorted later
    for child in sorted(root.iterdir(), key=lambda p: p.name):
        if child.name in _EXCLUDED_DIRS or not child.is_dir():
            continue
        if child.is_symlink():
            skipped.append({"name": child.name,
                            "errors": ["skill folder is a symlink"]})
            continue
        result = validate_skill(child)
        if not result.ok:
            skipped.append({"name": child.name, "errors": result.errors})
            continue
        entry = lock.get(child.name)
        skills.append(BundleSkill(
            name=child.name,
            version=result.version,
            source=entry.source if entry else None,
        ))
        files = sorted(
            (f for f in child.rglob("*")
             if f.is_file() and not f.is_symlink()
             and _is_bundleable(f.relative_to(child))),
            key=lambda f: f.relative_to(child).as_posix(),
        )
        for file in files:
            arcname = (Path(child.name) / file.relative_to(child)).as_posix()
            entries.append((arcname, file.read_bytes()))

    if not skills:
        detail = ("; ".join(
            f"{s['name']}: {', '.join(s['errors'])}" for s in skipped)
            or "directory is empty")
        raise SkillpackError(
            f"no valid skills to export from {root} ({detail})")

    manifest = {
        "format": BUNDLE_FORMAT,
        "kind": "skillpack-bundle",
        "skills": [s.to_dict() for s in skills],
        "lockfile": lockfile_present,
    }
    entries.append((MANIFEST_FILENAME, (
        json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()))
    if lockfile_present:
        exported = {s.name for s in skills}
        payload = {
            "format": LOCK_FORMAT,
            "skills": [lock[name].to_dict() for name in sorted(lock)
                       if name in exported],
        }
        entries.append((LOCK_FILENAME, (
            json.dumps(payload, indent=2) + "\n").encode()))

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    entries.sort(key=lambda e: e[0])
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for arcname, data in entries:
            _write_entry(zf, arcname, data)
    return ExportResult(
        archive=archive_path,
        directory=root,
        skills=tuple(skills),
        skipped=tuple(skipped),
        lockfile_included=lockfile_present,
        sha256=archive_sha256(archive_path),
    )


def _safe_members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """Return archive members, rejecting anything unsafe to extract.

    Absolute paths (POSIX or Windows-drive), ``..`` traversal, backslash
    separators, duplicate entries, symlinks, and non-regular files are
    all refused before a single byte is written.
    """
    members = zf.infolist()
    seen: set[str] = set()
    for member in members:
        name = member.filename
        if (not name or name.startswith(("/", "\\"))
                or _DRIVE_RE.match(name) or "\\" in name
                or ".." in PurePosixPath(name).parts):
            raise SkillpackError(f"unsafe path in archive: {name!r}")
        if name in seen:
            raise SkillpackError(f"duplicate entry in archive: {name!r}")
        seen.add(name)
        mode = member.external_attr >> 16
        if stat.S_IFMT(mode) and not member.is_dir() and not stat.S_ISREG(mode):
            kind = "symlink" if stat.S_ISLNK(mode) else "non-regular file"
            raise SkillpackError(
                f"refusing {kind} in archive: {name!r}")
    return members


def _parse_manifest(zf: zipfile.ZipFile) -> tuple[list[BundleSkill], bool]:
    try:
        data = json.loads(zf.read(MANIFEST_FILENAME).decode("utf-8"))
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SkillpackError(
            f"archive has no readable {MANIFEST_FILENAME} manifest — "
            "only bundles made by `skillpack export` can be imported"
        ) from exc
    if (not isinstance(data, dict)
            or data.get("kind") != "skillpack-bundle"
            or data.get("format") != BUNDLE_FORMAT
            or not isinstance(data.get("skills"), list)
            or not data["skills"]):
        raise SkillpackError(
            f"{MANIFEST_FILENAME} is not a skillpack bundle manifest")
    skills = []
    for item in data["skills"]:
        if not isinstance(item, dict) or not item.get("name"):
            raise SkillpackError(
                f"{MANIFEST_FILENAME} lists a skill without a name")
        name = item["name"]
        if PurePosixPath(name).name != name or name in {".", ".."}:
            raise SkillpackError(
                f"unsafe skill name in manifest: {name!r}")
        skills.append(BundleSkill(
            name=name,
            version=item.get("version") or None,
            source=item.get("source") or None,
        ))
    if len({s.name for s in skills}) != len(skills):
        raise SkillpackError(f"{MANIFEST_FILENAME} lists a skill twice")
    return skills, bool(data.get("lockfile"))


def _parse_bundled_lock(zf: zipfile.ZipFile) -> dict[str, LockEntry]:
    """Parse the bundled lockfile (same shape rules as read_lock)."""
    try:
        data = json.loads(zf.read(LOCK_FILENAME).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SkillpackError(
            f"bundled {LOCK_FILENAME} cannot be parsed") from exc
    if not isinstance(data, dict) or not isinstance(data.get("skills"), list):
        raise SkillpackError(f"bundled {LOCK_FILENAME} has an unexpected shape")
    entries: dict[str, LockEntry] = {}
    for item in data["skills"]:
        if not isinstance(item, dict) or not item.get("name") \
                or not item.get("source"):
            raise SkillpackError(
                f"bundled {LOCK_FILENAME} contains an entry without "
                "name/source")
        files = item.get("files")
        if files is not None and not (
                isinstance(files, dict)
                and all(isinstance(k, str) and isinstance(v, str)
                        for k, v in files.items())):
            raise SkillpackError(
                f"bundled {LOCK_FILENAME} contains a malformed files "
                f"record for {item['name']!r}")
        pinned = item.get("pinned", False)
        if not isinstance(pinned, bool):
            raise SkillpackError(
                f"bundled {LOCK_FILENAME} contains a malformed pinned "
                f"flag for {item['name']!r}")
        pinned_version = item.get("pinned_version")
        pinned_at = item.get("pinned_at")
        for field_name, value in (("pinned_version", pinned_version),
                                  ("pinned_at", pinned_at)):
            if value is not None and not isinstance(value, str):
                raise SkillpackError(
                    f"bundled {LOCK_FILENAME} contains a malformed "
                    f"{field_name} for {item['name']!r}")
        if not pinned:
            pinned_version = pinned_at = None
        entries[item["name"]] = LockEntry(
            name=item["name"], source=item["source"],
            version=item.get("version"),
            installed_at=item.get("installed_at"), files=files,
            pinned=pinned, pinned_version=pinned_version,
            pinned_at=pinned_at)
    return entries


def import_bundle(
    archive: str | Path,
    target_dir: str | Path = DEFAULT_SKILLS_DIR,
    force: bool = False,
) -> ImportResult:
    """Install every skill in a bundle *archive* into *target_dir*.

    All-or-nothing: unsafe paths/symlinks, a manifest that disagrees
    with the folders inside, any invalid skill, or (without *force*)
    any already-installed skill refuses the whole import before
    anything is installed. Lockfile entries for the imported skills
    are restored, merged over the target's existing entries.
    """
    archive_path = Path(archive).expanduser()
    if not archive_path.is_file():
        raise SkillpackError(f"archive not found: {archive_path}")
    target = Path(target_dir).expanduser()
    existing_lock = read_lock(target) if target.is_dir() else {}

    try:
        zf = zipfile.ZipFile(archive_path)
    except zipfile.BadZipFile as exc:
        raise SkillpackError(f"not a zip archive: {archive_path}") from exc
    with zf:
        members = [m for m in _safe_members(zf) if not m.is_dir()]
        names = {m.filename for m in members}
        skills, manifest_lockfile = _parse_manifest(zf)
        skill_names = {s.name for s in skills}

        top_files = {n for n in names if "/" not in n}
        unknown = top_files - {MANIFEST_FILENAME, LOCK_FILENAME}
        if unknown:
            raise SkillpackError(
                "unexpected top-level file(s) in bundle: "
                + ", ".join(sorted(unknown)))
        folders = {PurePosixPath(n).parts[0] for n in names if "/" in n}
        if folders != skill_names:
            raise SkillpackError(
                "bundle manifest does not match the skill folders inside "
                f"(manifest: {sorted(skill_names)}, "
                f"folders: {sorted(folders)})")
        for skill in skills:
            if f"{skill.name}/SKILL.md" not in names:
                raise SkillpackError(
                    f"bundle skill {skill.name!r} has no SKILL.md")
        bundled_lock = (_parse_bundled_lock(zf)
                        if LOCK_FILENAME in names else {})
        if manifest_lockfile != (LOCK_FILENAME in names):
            raise SkillpackError(
                "bundle manifest disagrees about the lockfile")

        # Overwrite pre-flight for the whole bundle, before installing.
        for skill in skills:
            dest = target / skill.name
            if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
                raise SkillpackError(
                    f"{dest} exists and is not a skill folder — "
                    "refusing to replace it")
            if dest.exists() and not force:
                raise SkillpackError(
                    f"{dest} already exists — pass --force to overwrite")

        # Extract to staging and validate every skill before installing
        # any of them, so an invalid bundle leaves the target untouched.
        target.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target) as tmp:
            staging = Path(tmp)
            for member in members:
                if "/" not in member.filename:
                    continue  # manifest / lockfile: handled, not extracted
                rel = PurePosixPath(member.filename)
                if not _is_bundleable(Path(*rel.parts[1:])):
                    continue  # caches in a hand-made bundle stay out
                dest = staging.joinpath(*rel.parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(zf.read(member.filename))
            for skill in skills:
                result = validate_skill(staging / skill.name)
                if not result.ok:
                    problems = "; ".join(result.errors)
                    raise SkillpackError(
                        f"refusing to import invalid skill "
                        f"{skill.name!r}: {problems}")
            installed = tuple(
                install_skill(staging / s.name, target, force=force)
                for s in skills)

    # Restore lockfile entries for exactly the imported skills: the
    # bundled entry when there is one (installed_at preserved), else
    # the manifest's recorded source.
    restored: list[str] = []
    merged = dict(existing_lock)
    for skill in skills:
        entry = bundled_lock.get(skill.name)
        if entry is None and skill.source:
            entry = LockEntry(name=skill.name, source=skill.source,
                              version=skill.version)
        if entry is not None:
            merged[skill.name] = entry
            restored.append(skill.name)
    if restored:
        _write_lock(target, merged)
    return ImportResult(
        archive=archive_path,
        target=target,
        skills=tuple(skills),
        installed=installed,
        lockfile_restored=tuple(restored),
    )
