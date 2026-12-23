"""Pin installed skills to a known-good version.

``skillpack pin NAME...`` marks a recorded install as pinned in the
lockfile, recording the version pinned at (``pinned_version``) and
when (``pinned_at``); ``skillpack update`` then skips it (status ``pinned``)
instead of re-installing from its source, so a bulk update can never
move a skill you have deliberately frozen. ``--force`` on update is
the explicit override (and the pin itself is kept, so the next plain
update skips it again); ``skillpack unpin NAME...`` removes the mark.
``skillpack pin --list`` (or bare ``skillpack pin``) lists the pins.

Only recorded installs can be pinned: the pin lives in the lockfile
entry, so a folder with no entry (installed by hand, or before the
lockfile existed) must be reinstalled once to record its source
first — pinning it would have nowhere durable to live. Pinning also
requires the folder to be present (you pin a version you actually
have); unpinning only needs the entry, so a pinned skill whose
folder was deleted by hand can still be unpinned and then restored
by ``update``.

Pin and unpin are idempotent: pinning an already-pinned skill (or
unpinning one that is not pinned) succeeds and reports that nothing
changed, rather than failing a batch over a state that is already
what was asked for. The one exception is drift: if a forced update,
reinstall, or bump moved the installed version away from the pinned
version, pinning again re-pins at the version now installed (the
deliberate "this new version is the known-good one now"), reported
as a change. A legacy pin with no recorded ``pinned_version`` holds
the recorded install version.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .core import DEFAULT_SKILLS_DIR, SkillpackError
from .lockfile import _write_lock, read_lock
from .validate import validate_skill


@dataclass
class PinResult:
    """One skill's pin/unpin verdict.

    ``status`` is ``pinned`` / ``already-pinned`` / ``unpinned`` /
    ``not-pinned`` for a successful call, or ``failed`` in a batch
    report (with ``error`` set). ``changed`` is True exactly when
    this call flipped the lockfile state. ``pinned`` is the state
    after the call (for a failure, the state found, if any).
    """

    name: str
    status: str
    pinned: bool
    changed: bool = False
    version: str | None = None
    source: str | None = None
    detail: str = ""
    error: str | None = None
    # Version the pin holds after the call (the effective pinned
    # version, so a legacy flag-only pin reports its recorded
    # version); None when not pinned after the call.
    pinned_version: str | None = None
    pinned_at: str | None = None

    @property
    def drifted(self) -> bool:
        """Pinned, but the installed version moved off the pin."""
        return bool(self.pinned and self.pinned_version
                    and self.version
                    and self.pinned_version != self.version)

    @property
    def ok(self) -> bool:
        return self.status != "failed"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "ok": self.ok,
            "pinned": self.pinned,
            "changed": self.changed,
            "version": self.version,
            "source": self.source,
            "detail": self.detail,
            "error": self.error,
            "pinned_version": self.pinned_version,
            "pinned_at": self.pinned_at,
            "drifted": self.drifted,
        }


@dataclass
class PinReport:
    """Outcome of a batch pin/unpin over one skills directory."""

    target: Path
    action: str  # "pin" or "unpin"
    results: list[PinResult] = field(default_factory=list)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == "failed")

    @property
    def changed(self) -> int:
        return sum(1 for r in self.results if r.changed)

    @property
    def summary(self) -> dict:
        return {
            "total": len(self.results),
            "changed": self.changed,
            "unchanged": sum(1 for r in self.results
                             if r.ok and not r.changed),
            "failed": self.failed,
        }

    def to_dict(self) -> dict:
        return {
            "target": str(self.target),
            "action": self.action,
            "count": len(self.results),
            "summary": self.summary,
            "results": [r.to_dict() for r in self.results],
        }


def _check_name(name: str) -> None:
    if not name or name in {".", ".."} or Path(name).name != name:
        raise SkillpackError(
            f"{name!r} is not a skill name — pass the folder name of "
            "an installed skill, not a path")


def _set_pin(name: str, target: str | Path, pinned: bool) -> PinResult:
    _check_name(name)
    root = Path(target).expanduser()
    entries = read_lock(root)
    entry = entries.get(name)
    folder = root / name
    if entry is None:
        if folder.is_dir():
            raise SkillpackError(
                f"{name!r} is installed but has no lockfile entry, so "
                "there is nowhere to record a pin — reinstall it once "
                "(`skillpack install <source> --force`) to record its "
                "source, then pin it")
        known = ", ".join(sorted(entries)) or "none"
        raise SkillpackError(
            f"{name!r} is not installed in {root} "
            f"(recorded: {known})")
    if entry.pinned == pinned and not (pinned and entry.pin_drifted):
        return PinResult(
            name=name,
            status="already-pinned" if pinned else "not-pinned",
            pinned=pinned, changed=False,
            version=entry.version, source=entry.source,
            pinned_version=entry.effective_pinned_version,
            pinned_at=entry.pinned_at if pinned else None,
            detail=("already pinned; nothing changed" if pinned
                    else "not pinned; nothing changed"))
    if pinned and not folder.is_dir():
        raise SkillpackError(
            f"{name!r} is recorded in the lockfile but its folder is "
            f"gone from {root} — run `skillpack update {name}` to "
            "reinstall it first, then pin the version you have")
    was_pinned_version = entry.effective_pinned_version
    if pinned:
        # Pin the version actually installed: the recorded version,
        # falling back to the folder's declared version for entries
        # recorded without one.
        current = entry.version or validate_skill(folder).version
        entry.pinned = True
        entry.pinned_version = current
        entry.pinned_at = datetime.now(
            timezone.utc).isoformat(timespec="seconds")
        _write_lock(root, entries)
        if was_pinned_version and was_pinned_version != current:
            detail = (f"re-pinned at v{current} (was pinned at "
                      f"v{was_pinned_version}); update will skip it "
                      "(--force overrides; "
                      f"`skillpack unpin {name}` removes the pin)")
        else:
            detail = ("update will skip it (--force overrides; "
                      f"`skillpack unpin {name}` removes the pin)")
        return PinResult(
            name=name, status="pinned", pinned=True, changed=True,
            version=entry.version, source=entry.source,
            pinned_version=entry.pinned_version,
            pinned_at=entry.pinned_at, detail=detail)
    entry.pinned = False
    entry.pinned_version = None
    entry.pinned_at = None
    _write_lock(root, entries)
    detail = "update will refresh it again"
    if was_pinned_version:
        detail = (f"was pinned at v{was_pinned_version}; "
                  "update will refresh it again")
    return PinResult(
        name=name, status="unpinned", pinned=False, changed=True,
        version=entry.version, source=entry.source, detail=detail)


def pin_skill(name: str,
              target: str | Path = DEFAULT_SKILLS_DIR) -> PinResult:
    """Pin the recorded install *name* in *target* against updates.

    Records the pinned version and time in the lockfile entry.
    Idempotent: an already-pinned skill reports ``already-pinned``
    with ``changed`` False — unless the installed version drifted
    off the pin (forced update / reinstall / bump), in which case
    pinning again re-pins at the installed version. Raises
    :class:`SkillpackError` when the
    skill is not installed, is installed but unrecorded (no lockfile
    entry to hold the pin), or is recorded but its folder is gone.
    """
    return _set_pin(name, target, True)


def unpin_skill(name: str,
                target: str | Path = DEFAULT_SKILLS_DIR) -> PinResult:
    """Remove the pin from the recorded install *name* in *target*.

    Idempotent: a skill that is not pinned reports ``not-pinned``
    with ``changed`` False. Only the lockfile entry is required, so
    a pinned skill whose folder is gone can still be unpinned.
    Raises :class:`SkillpackError` when there is no lockfile entry.
    """
    return _set_pin(name, target, False)


def _batch(names, target, pinned: bool) -> PinReport:
    root = Path(target).expanduser()
    report = PinReport(target=root,
                       action="pin" if pinned else "unpin")
    # Dedupe, keep order — pinning twice in one batch is one pin.
    for name in dict.fromkeys(names):
        try:
            report.results.append(_set_pin(name, root, pinned))
        except SkillpackError as exc:
            report.results.append(PinResult(
                name=name, status="failed", pinned=False,
                error=str(exc)))
    return report


def pin_skills(names,
               target: str | Path = DEFAULT_SKILLS_DIR) -> PinReport:
    """Pin every name in *names*; one failure never stops the rest."""
    return _batch(names, target, True)


def unpin_skills(names,
                 target: str | Path = DEFAULT_SKILLS_DIR) -> PinReport:
    """Unpin every name in *names*; one failure never stops the rest."""
    return _batch(names, target, False)


def list_pins(target: str | Path = DEFAULT_SKILLS_DIR) -> list[PinResult]:
    """Every pinned skill in *target*, sorted by name.

    ``pinned_version`` is the effective version held (a legacy
    flag-only pin reports its recorded version); a result whose
    installed ``version`` differs is ``drifted`` and says so in
    ``detail``.
    """
    entries = read_lock(target)
    pins = []
    for entry in sorted(entries.values(), key=lambda e: e.name):
        if not entry.pinned:
            continue
        detail = ""
        if entry.pin_drifted:
            detail = (f"installed v{entry.version} has drifted from "
                      f"the pin at v{entry.effective_pinned_version}; "
                      f"`skillpack pin {entry.name}` re-pins at "
                      f"v{entry.version}")
        pins.append(PinResult(
            name=entry.name, status="pinned", pinned=True,
            version=entry.version, source=entry.source, detail=detail,
            pinned_version=entry.effective_pinned_version,
            pinned_at=entry.pinned_at))
    return pins


def pinned_names(target: str | Path = DEFAULT_SKILLS_DIR) -> list[str]:
    """Names of the pinned skills in *target*, sorted."""
    return [result.name for result in list_pins(target)]
