"""Preview an install without performing it: ``skillpack preview``.

``install`` copies first and explains later; ``preview`` answers the
questions a careful user asks *before* anything lands on disk, for
every source ``install`` accepts — a local folder, a
``.skillpack.zip`` archive, or a ``github:owner/repo[/path][@ref]``
spec (downloaded to a temporary folder, never into the skills
directory):

* What skill is this — name, description, version, author?
* Is it valid, exactly as ``install`` would judge it, and what are
  its warnings?
* What files would arrive, and how big are they in total (caches
  excluded, as in ``stats``)?
* Where would it land, and is that spot free — or does a skill of
  that name already exist there (so ``install`` would need
  ``--force``), or is the source folder itself the destination?

The verdict is one ``status``: ``ready`` (a plain ``install`` would
succeed), ``blocked-invalid`` (validation errors; ``install`` would
refuse), ``blocked-exists`` (destination taken; ``install --force``
would overwrite), or ``blocked-same-folder`` (source and destination
are the same folder). An invalid skill is *reported*, not raised —
seeing why it would be refused is the point of previewing. What
still raises :class:`~skillpack.core.SkillpackError`, exactly as
``install`` would fail, is a source that cannot be read at all: a
missing folder or archive, an unsafe or malformed archive, an
unparseable GitHub spec, a repo with no skill or several skills and
no path to pick one. Nothing is written to the target directory,
and no lockfile entry is recorded.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .core import DEFAULT_SKILLS_DIR, SkillpackError
from .github import (
    Fetcher,
    _extract_tarball,
    _fetch,
    _locate_skill,
    _skill_name,
    is_github_spec,
    parse_github_source,
)
from .pack import ARCHIVE_SUFFIX, _safe_members
from .stats import _IGNORED_DIRS, _IGNORED_FILES
from .validate import validate_skill


@dataclass(frozen=True)
class PreviewResult:
    """What ``preview_install`` learned about one install source."""

    source: str  # as given on the command line / API call
    source_kind: str  # "folder" | "archive" | "github"
    recorded_source: str  # what install would write to the lockfile
    name: str  # declared skill name (folder name when undeclared)
    description: str | None
    version: str | None
    author: str | None
    files: tuple[tuple[str, int], ...]  # (path inside skill, size)
    total_size: int
    destination: Path  # where install would put it
    status: str  # ready | blocked-invalid | blocked-exists |
    #              blocked-same-folder
    errors: tuple[str, ...]
    warnings: tuple[str, ...]

    @property
    def ready(self) -> bool:
        """True when a plain ``install`` (no ``--force``) would succeed."""
        return self.status == "ready"

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "source_kind": self.source_kind,
            "recorded_source": self.recorded_source,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "author": self.author,
            "files": [{"name": n, "size": s} for n, s in self.files],
            "file_count": len(self.files),
            "total_size": self.total_size,
            "destination": str(self.destination),
            "status": self.status,
            "ready": self.ready,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }


def _list_files(folder: Path) -> tuple[tuple[str, int], ...]:
    """Every file install would copy, caches excluded, sorted by path."""
    found: list[tuple[str, int]] = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if d not in _IGNORED_DIRS]
        for filename in filenames:
            if filename in _IGNORED_FILES or filename.endswith(".pyc"):
                continue
            path = Path(dirpath) / filename
            try:
                size = path.lstat().st_size
            except OSError:
                size = 0  # vanished mid-walk; list the file, not its size
            found.append((path.relative_to(folder).as_posix(), size))
    return tuple(sorted(found))


def _describe(
    source: str,
    source_kind: str,
    recorded_source: str,
    folder: Path,
    target_dir: str | Path,
    same_folder: bool = False,
) -> PreviewResult:
    """Validate *folder* and build the preview verdict for it."""
    result = validate_skill(folder)
    name = result.name or folder.name
    files = _list_files(folder) if folder.is_dir() else ()
    destination = Path(target_dir).expanduser() / name
    if same_folder:
        status = "blocked-same-folder"
    elif not result.ok:
        status = "blocked-invalid"
    elif destination.exists() or destination.is_symlink():
        status = "blocked-exists"
    else:
        status = "ready"
    return PreviewResult(
        source=source,
        source_kind=source_kind,
        recorded_source=recorded_source,
        name=name,
        description=result.description,
        version=result.version,
        author=result.author,
        files=files,
        total_size=sum(size for _n, size in files),
        destination=destination,
        status=status,
        errors=tuple(result.errors),
        warnings=tuple(result.warnings),
    )


def _preview_archive(
    source: str, archive_path: Path, target_dir: str | Path
) -> PreviewResult:
    """Extract an archive to a temp folder and preview what is inside."""
    if not archive_path.is_file():
        raise SkillpackError(f"archive not found: {archive_path}")
    try:
        zf = zipfile.ZipFile(archive_path)
    except zipfile.BadZipFile as exc:
        raise SkillpackError(f"not a zip archive: {archive_path}") from exc
    with zf:
        members = _safe_members(zf)
        top_levels = {Path(m.filename).parts[0] for m in members
                      if m.filename.strip("/")}
        if len(top_levels) != 1:
            raise SkillpackError(
                "archive must contain exactly one top-level skill folder, "
                f"found: {sorted(top_levels) or 'none'}"
            )
        skill_name = top_levels.pop()
        with tempfile.TemporaryDirectory(prefix="skillpack-preview-") as tmp:
            extracted = Path(tmp) / skill_name
            extracted.mkdir()
            for member in members:
                rel = Path(member.filename).relative_to(skill_name)
                if not rel.parts:
                    continue
                dest = extracted / rel
                if member.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(zf.read(member))
            return _describe(
                source, "archive", str(archive_path.resolve()),
                extracted, target_dir,
            )


def _preview_github(
    source: str, target_dir: str | Path, fetch: Fetcher | None
) -> PreviewResult:
    """Download a GitHub skill to a temp folder and preview it there."""
    parsed = parse_github_source(source)
    data = (fetch or _fetch)(parsed.tarball_url)
    with tempfile.TemporaryDirectory(prefix="skillpack-preview-") as tmp:
        tmp_path = Path(tmp)
        repo_root = _extract_tarball(data, tmp_path / "repo")
        skill_dir = _locate_skill(repo_root, parsed)
        # Stage under the declared name so validation (name == folder)
        # judges it exactly as install_from_github would.
        staged = tmp_path / "stage" / _skill_name(skill_dir)
        staged.parent.mkdir(parents=True)
        shutil.copytree(skill_dir, staged)
        return _describe(source, "github", source, staged, target_dir)


def preview_install(
    source: str,
    target_dir: str | Path = DEFAULT_SKILLS_DIR,
    fetch: Fetcher | None = None,
) -> PreviewResult:
    """Preview installing *source* into *target_dir*; write nothing.

    *source* is anything ``install`` accepts: a skill folder, a
    ``.skillpack.zip`` archive, or ``github:owner/repo[/path][@ref]``
    (*fetch* injects the HTTP getter for tests, as in
    :func:`~skillpack.github.install_from_github`). The target
    directory is only inspected, never created or modified.
    """
    if is_github_spec(source):
        return _preview_github(source, target_dir, fetch)
    path = Path(source).expanduser()
    if path.is_file() and path.name.endswith(ARCHIVE_SUFFIX):
        return _preview_archive(source, path, target_dir)
    if not path.exists():
        raise SkillpackError(f"no such skill folder or archive: {path}")
    if not path.is_dir():
        raise SkillpackError(
            f"not a skill folder or {ARCHIVE_SUFFIX} archive: {path}")
    destination = Path(target_dir).expanduser() / (
        validate_skill(path).name or path.name)
    same_folder = (
        destination.exists()
        and path.resolve() == destination.resolve()
    )
    return _describe(
        source, "folder", str(path.resolve()), path, target_dir,
        same_folder=same_folder,
    )
