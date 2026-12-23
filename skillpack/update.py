"""Update installed skills from their recorded lockfile sources.

``skillpack update [NAME...]`` re-installs skills from the source
recorded at install time (a local folder, a ``.skillpack.zip``
archive, or a ``github:`` spec), so nobody has to remember where each
skill came from. With no names it updates every recorded skill —
installed folders with no lockfile entry are reported
``skipped-no-source`` instead of being silently ignored, because
there is no source to update them *from* (reinstall once to record
one). Several names update in one batch: every requested skill is
attempted in order, one failure never stops the rest, and the report
carries a per-skill verdict plus summary counts. Repeated names are
attempted once. Exit code (in the CLI) is 1 when any skill failed;
skipped and up-to-date skills do not fail the run.

Verdicts, one per skill:

- ``updated`` — re-installed from the recorded source; the lockfile
  entry's version and install time are refreshed.
- ``up-to-date`` — the recorded *local* source declares the same
  version as the installed copy (or an older one: update never
  silently downgrades), so nothing was re-installed. ``--force``
  re-installs anyway — the escape hatch for content changed without
  a version bump, and for deliberate rollbacks. A missing installed
  folder is always re-installed, whatever the versions say.
- ``pinned`` — the user pinned this install (``skillpack pin``) to
  a known-good version, so update leaves it exactly as it is, in a
  dry run too. ``--force`` is the explicit override and proceeds;
  the pin itself is kept, so the next plain update skips it again.
- ``skipped-no-source`` — installed, but no lockfile entry records
  where it came from.
- ``failed`` — with the reason: an unknown name, a recorded source
  that is gone, unreadable, or invalid, or a reinstall that itself
  failed. A failed reinstall never clobbers the installed copy:
  the new copy is staged and validated in a temporary folder first
  and only then swapped in. A skill renamed after install updates
  under its recorded (new) name — the staged copy's folder and
  frontmatter name are rewritten to match, exactly as ``rename``
  left them — so the old name is never resurrected alongside it.
- ``would-update`` / ``would-check`` — the ``--dry-run`` verdicts.
  A dry run writes nothing: no skill folder, no lockfile entry, not
  even the target directory. Versions are compared exactly as
  :mod:`skillpack.outdated` compares them — the recorded local
  source re-read, plus the registry index (``--index FILE``, or the
  default registry when it exists). A local source with a newer
  version, no comparable version, or a missing installed folder
  reports ``would-update``; an equal/older local source reports
  ``up-to-date``. GitHub sources are never fetched in a dry run
  (the same offline rule ``outdated`` follows): a registry entry
  proving a newer version reports ``would-update``, otherwise the
  honest verdict is ``would-check`` — a real update would fetch the
  repository and reinstall, and only then know the version. For the
  same reason a real update always fetches a GitHub source rather
  than trusting a registry entry that merely matches: the registry
  can lag the repository, the fetch cannot.

When a version cannot be compared at all (either side declares
none, or an unparseable one) a real update re-installs, as it always
has — versionless skills still refresh.
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError, install_skill, list_skills
from .github import install_from_github, is_github_spec
from .lockfile import read_lock, record_install
from .outdated import check_outdated, compare_versions
from .pack import ARCHIVE_SUFFIX, inspect_archive, unpack_skill
from .rename import _rewrite_name
from .validate import validate_skill

#: Every status a result can carry, in report-summary order.
STATUSES = ("updated", "up-to-date", "would-update", "would-check",
            "pinned", "skipped-no-source", "failed")


@dataclass
class UpdateResult:
    """One skill's update verdict.

    ``version`` is the version after the update (``updated``), the
    installed version (``up-to-date`` / ``skipped-no-source``), or
    the available version when one is known (``would-update``);
    ``available_version``/``checked_via`` mirror ``outdated``'s
    fields (``"source"``, ``"registry"``, or ``"source+registry"``).
    ``error`` is set exactly when ``status`` is ``"failed"``.
    """

    name: str
    status: str
    source: str | None = None
    previous_version: str | None = None
    version: str | None = None
    available_version: str | None = None
    checked_via: str | None = None
    destination: str | None = None
    detail: str = ""
    error: str | None = None
    pinned: bool = False
    # Effective version the pin holds (legacy flag-only pins report
    # the recorded version); None when not pinned.
    pinned_version: str | None = None

    @property
    def ok(self) -> bool:
        """True when this skill did not fail (skips included)."""
        return self.status != "failed"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "ok": self.ok,
            "source": self.source,
            "previous_version": self.previous_version,
            "version": self.version,
            "available_version": self.available_version,
            "checked_via": self.checked_via,
            "destination": self.destination,
            "detail": self.detail,
            "error": self.error,
            "pinned": self.pinned,
            "pinned_version": self.pinned_version,
        }


@dataclass
class UpdateReport:
    """Outcome of updating one skills directory."""

    target: Path
    dry_run: bool = False
    force: bool = False
    results: list[UpdateResult] = field(default_factory=list)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == "failed")

    @property
    def summary(self) -> dict:
        counts = {status: 0 for status in STATUSES}
        for result in self.results:
            counts[result.status] = counts.get(result.status, 0) + 1
        return {"total": len(self.results), **counts}

    def to_dict(self) -> dict:
        return {
            "target": str(self.target),
            "dry_run": self.dry_run,
            "force": self.force,
            "count": len(self.results),
            "summary": self.summary,
            "results": [r.to_dict() for r in self.results],
        }


def install_from_source(source: str, target: str | Path,
                        force: bool = False) -> Path:
    """Install from any supported source and record it in the lockfile.

    The one install path shared by ``install`` and ``update``: a
    ``github:`` spec, a ``.skillpack.zip`` archive, or a local
    folder, with the recorded source being the spec as given or the
    resolved local path. Returns the installed folder.
    """
    if is_github_spec(source):
        dest = install_from_github(source, target, force=force)
        recorded = source
    else:
        path = Path(source).expanduser()
        if path.is_file() and path.name.endswith(ARCHIVE_SUFFIX):
            dest = unpack_skill(path, target, force=force)
        else:
            dest = install_skill(path, target, force=force)
        recorded = str(path.resolve())
    record_install(target, dest.name, recorded,
                   version=validate_skill(dest).version)
    return dest


def _inspect_local_source(source: str) -> tuple[str | None, str | None, str | None]:
    """(declared name, version, problem) from a recorded local source.

    A problem means a real update would fail, worded as the failure
    itself so a dry run can report it verbatim.
    """
    path = Path(source).expanduser()
    if path.is_file() and path.name.endswith(ARCHIVE_SUFFIX):
        try:
            info = inspect_archive(path)
        except SkillpackError as exc:
            return None, None, str(exc)
        return info.name, info.version, None
    if path.is_dir():
        result = validate_skill(path)
        if not result.ok:
            problems = "; ".join(result.errors)
            return None, None, (
                f"refusing to install invalid skill {path}: {problems}")
        return result.name, result.version, None
    if path.exists():
        return None, None, (
            f"recorded source is not a skill folder or archive: {path}")
    return None, None, f"recorded source no longer exists: {path}"


def update_skills(names: list[str] | tuple[str, ...] | None = None,
                  target: str | Path = ".",
                  dry_run: bool = False,
                  force: bool = False,
                  index: str | Path | None = None,
                  env: dict | None = None) -> UpdateReport:
    """Update *names* (default: every recorded skill) in *target*.

    Every requested skill is attempted, in the order given
    (duplicates once); with no names, recorded skills and
    unrecorded installed folders are reported together, sorted by
    name. Per-skill problems become ``failed``/``skipped-no-source``
    results rather than raising. What still raises
    :class:`~skillpack.core.SkillpackError` is a problem with the
    directory as a whole: a corrupt lockfile, or an explicitly named
    registry *index* that cannot be read (as in ``outdated``).
    A bare update of a directory with nothing recorded and nothing
    installed returns an empty report — the CLI turns that into the
    familiar "no installs recorded" error. ``dry_run`` writes
    nothing at all.
    """
    root = Path(target).expanduser()
    lock = read_lock(root)
    folders = {}
    if root.is_dir():
        folders = {skill.path.name: skill for skill in list_skills(root)
                   if (skill.path / "SKILL.md").is_file()}
    # Version comparison, outdated-style: recorded local source plus
    # registry. Read-only; skipped when there is no directory yet
    # (nothing recorded, nothing installed — every name is unknown).
    freshness = {}
    if root.is_dir():
        freshness = {entry.name: entry
                     for entry in check_outdated(root, index=index,
                                                 env=env).entries}

    if names:
        wanted = list(dict.fromkeys(names))  # dedupe, keep order
    else:
        wanted = sorted(set(lock) | set(folders))

    report = UpdateReport(target=root, dry_run=dry_run, force=force)
    for name in wanted:
        report.results.append(_update_one(
            name, root, lock, folders, freshness,
            dry_run=dry_run, force=force))
    return report


def _update_one(name, root, lock, folders, freshness, *, dry_run, force):
    entry = lock.get(name)
    folder = folders.get(name)
    installed_version = (folder.result.version if folder
                         else entry.version if entry else None)
    result = UpdateResult(
        name=name, status="failed",
        source=entry.source if entry else None,
        previous_version=installed_version,
        version=installed_version,
        destination=str(root / name),
    )
    fresh = freshness.get(name)
    if fresh is not None:
        result.available_version = fresh.available_version
        result.checked_via = fresh.checked_via

    if entry is None:
        if folder is not None:
            result.status = "skipped-no-source"
            result.detail = ("no recorded source — reinstall it once "
                             "to record its source")
            return result
        known = ", ".join(sorted(lock)) or "none"
        result.destination = None
        result.error = f"{name!r} is not in the lockfile (recorded: {known})"
        return result

    result.pinned = entry.pinned
    result.pinned_version = entry.effective_pinned_version
    if entry.pinned and not force:
        # A pin is checked before the source is even inspected: a
        # pinned skill stays put whatever its source now holds (or
        # whether the source still exists at all).
        result.status = "pinned"
        held_version = entry.effective_pinned_version or installed_version
        held = f" at v{held_version}" if held_version else ""
        drift = ""
        if entry.pin_drifted:
            drift = (f"installed v{entry.version} has drifted from "
                     f"the pin; `skillpack pin {name}` re-pins at "
                     f"v{entry.version}; ")
        result.detail = (
            f"pinned{held} — update skipped; {drift}"
            f"`skillpack unpin {name}` to let it move, "
            "or --force to update anyway (pin kept)")
        return result

    if is_github_spec(entry.source):
        return _update_github(result, entry, root,
                              dry_run=dry_run, force=force)

    source_name, source_version, problem = _inspect_local_source(entry.source)
    if problem is not None:
        result.error = problem
        return result
    # A renamed skill's source still declares its old name; the
    # recorded name wins (see module docstring), noted in detail.
    name_note = ""
    if source_name != name:
        name_note = (f"source declares {source_name!r}; installed "
                     f"under the recorded name {name!r}")
    if result.available_version is None and source_version:
        result.available_version = source_version
        result.checked_via = "source"

    folder_exists = (root / name).is_dir()
    order = compare_versions(source_version, installed_version)
    if folder_exists and not force and order is not None and order <= 0:
        result.status = "up-to-date"
        if order == 0:
            result.detail = ("source version matches the installed "
                             "version; --force reinstalls anyway")
        else:
            result.detail = (
                f"installed v{installed_version} is newer than source "
                f"v{source_version}; --force reinstalls (downgrade)")
        if name_note:
            result.detail += f"; {name_note}"
        registry_order = compare_versions(result.available_version,
                                          installed_version)
        if (result.checked_via and "registry" in result.checked_via
                and registry_order is not None and registry_order > 0):
            result.detail += (
                f"; the registry knows v{result.available_version}, "
                "but the recorded source is what update reinstalls from")
        return result

    if dry_run:
        result.status = "would-update"
        result.version = source_version or installed_version
        if not folder_exists:
            result.detail = "installed folder is gone; update would reinstall it"
        elif force and order is not None and order <= 0:
            result.detail = "--force would reinstall from the recorded source"
        elif order is not None and order > 0:
            result.detail = "newer version at the recorded source"
        else:
            result.detail = ("no comparable version; update would "
                             "reinstall from the recorded source")
        if name_note:
            result.detail += f"; {name_note}"
        return result

    result = _reinstall(result, entry, root)
    if result.status == "updated" and name_note:
        result.detail = "; ".join(
            part for part in (result.detail, name_note) if part)
    return result


def _update_github(result, entry, root, *, dry_run, force):
    if dry_run:
        order = compare_versions(result.available_version,
                                 result.previous_version)
        if order is not None and order > 0:
            result.status = "would-update"
            result.version = result.available_version
            result.detail = ("registry knows a newer version; update "
                             "would fetch the GitHub source and reinstall")
        else:
            result.status = "would-check"
            result.detail = ("GitHub source is not fetched in a dry "
                             "run; a real update would fetch it and "
                             "reinstall")
            if result.available_version:
                result.detail += (
                    f" (registry knows v{result.available_version}, "
                    "which does not prove the repository matches)")
        return result
    # A real update always fetches: a matching registry entry can
    # lag the repository, so it never proves "up-to-date".
    return _reinstall(result, entry, root)


def _reinstall(result, entry, root):
    """Stage, validate, then swap in a fresh copy from the source.

    Staging first means a fetch or validation failure leaves the
    installed copy exactly as it was. The staged copy is renamed to
    the recorded name when the source declares a different one (a
    skill renamed after install), folder and frontmatter together.
    The lockfile entry keeps its recorded source string verbatim.
    """
    try:
        with tempfile.TemporaryDirectory(
                prefix="skillpack-update-") as tmp:
            stage = Path(tmp) / "stage"
            stage.mkdir()
            dest = install_from_source(entry.source, stage, force=True)
            if dest.name != result.name:
                renamed = stage / result.name
                dest.rename(renamed)
                skill_file = renamed / "SKILL.md"
                skill_file.write_text(
                    _rewrite_name(
                        skill_file.read_text(encoding="utf-8"),
                        result.name),
                    encoding="utf-8")
                dest = renamed
            validation = validate_skill(dest)
            if not validation.ok:
                problems = "; ".join(validation.errors)
                raise SkillpackError(
                    f"refusing to install invalid skill {dest}: {problems}")
            root.mkdir(parents=True, exist_ok=True)
            final = root / result.name
            if final.is_symlink() or (final.exists()
                                      and not final.is_dir()):
                raise SkillpackError(
                    f"{final} exists and is not a skill folder — "
                    "refusing to overwrite it")
            if final.is_dir():
                shutil.rmtree(final)
            shutil.move(str(dest), str(final))
        result.version = validate_skill(final).version
        result.destination = str(final)
        record_install(root, result.name, entry.source,
                       version=result.version)
    except (SkillpackError, OSError) as exc:
        result.error = str(exc)
        return result
    result.status = "updated"
    if (result.previous_version and result.version
            and result.previous_version != result.version):
        result.detail = (f"v{result.previous_version} -> "
                         f"v{result.version}")
    if entry.pinned:
        # Only reachable via --force; record_install kept the pin
        # (and its pinned version, so the move shows as drift).
        held = entry.effective_pinned_version
        note = "updated despite the pin (--force); pin kept"
        if held and result.version and held != result.version:
            note = (f"updated despite the pin at v{held} (--force); "
                    f"pin kept — `skillpack pin {result.name}` "
                    f"re-pins at v{result.version}")
        result.detail = "; ".join(part for part in (
            result.detail, note) if part)
    return result
