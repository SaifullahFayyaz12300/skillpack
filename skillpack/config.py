"""User configuration: where skills live by default.

Resolution order for the default skills directory (first match wins):

1. ``$SKILLPACK_SKILLS_DIR`` environment variable
2. ``skills_dir`` in the config file
   (``$SKILLPACK_CONFIG``, else ``$XDG_CONFIG_HOME/skillpack/config.toml``,
   else ``~/.config/skillpack/config.toml``)
3. ``~/.config/skills``

The config file is deliberately tiny TOML — one key today::

    # skillpack configuration
    skills_dir = "~/my-skills"

``~`` and ``$VAR`` references in the value are expanded. Unknown keys are
ignored so newer config files stay readable by older versions; a malformed
``skills_dir`` line is an error rather than a silent fallback, because
installing into the wrong directory is worse than failing loudly.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from .core import DEFAULT_SKILLS_DIR, SkillpackError

CONFIG_FILENAME = "config.toml"

_SKILLS_DIR_RE = re.compile(
    r"""^\s*skills_dir\s*=\s*(?:"([^"]*)"|'([^']*)')\s*(?:#.*)?$"""
)


@dataclass
class Config:
    """Resolved configuration and where each value came from."""

    skills_dir: Path
    # "env", "config", or "default"
    skills_dir_source: str
    config_path: Path
    config_exists: bool

    def to_dict(self) -> dict:
        return {
            "skills_dir": str(self.skills_dir),
            "skills_dir_source": self.skills_dir_source,
            "config_path": str(self.config_path),
            "config_exists": self.config_exists,
        }


def config_path(env: dict | None = None) -> Path:
    """Where the config file lives, honouring env overrides."""
    env = os.environ if env is None else env
    explicit = env.get("SKILLPACK_CONFIG")
    if explicit:
        return Path(explicit).expanduser()
    xdg = env.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "skillpack" / CONFIG_FILENAME


def _expand(value: str, env: dict) -> Path:
    # Explicit env mapping wins; expandvars (process env) fills the rest.
    expanded = value
    for key, val in env.items():
        expanded = expanded.replace(f"${{{key}}}", val).replace(f"${key}", val)
    expanded = os.path.expandvars(expanded)
    return Path(expanded).expanduser()


def _read_skills_dir(path: Path, env: dict) -> Path | None:
    """The configured skills_dir, or None if the file sets none."""
    if not path.is_file():
        return None
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise SkillpackError(f"cannot read config {path}: {exc}") from exc
    found: Path | None = None
    for lineno, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("["):
            continue
        if not stripped.startswith("skills_dir"):
            continue  # unknown keys are ignored, not errors
        match = _SKILLS_DIR_RE.match(line)
        if not match:
            raise SkillpackError(
                f"{path}:{lineno}: skills_dir must be a quoted string, "
                f'e.g. skills_dir = "~/my-skills"'
            )
        value = match.group(1) if match.group(1) is not None else match.group(2)
        if not value.strip():
            raise SkillpackError(f"{path}:{lineno}: skills_dir is empty")
        found = _expand(value, env)
    return found


def load_config(env: dict | None = None) -> Config:
    """Resolve the effective configuration."""
    env = dict(os.environ if env is None else env)
    path = config_path(env)
    from_env = env.get("SKILLPACK_SKILLS_DIR")
    if from_env:
        return Config(
            skills_dir=_expand(from_env, env),
            skills_dir_source="env",
            config_path=path,
            config_exists=path.is_file(),
        )
    from_file = _read_skills_dir(path, env)
    if from_file is not None:
        return Config(
            skills_dir=from_file,
            skills_dir_source="config",
            config_path=path,
            config_exists=True,
        )
    return Config(
        skills_dir=DEFAULT_SKILLS_DIR,
        skills_dir_source="default",
        config_path=path,
        config_exists=path.is_file(),
    )


def default_skills_dir(env: dict | None = None) -> Path:
    """The directory install/update/doctor/list use when none is given."""
    return load_config(env).skills_dir


def set_skills_dir(directory: str | Path, env: dict | None = None) -> Config:
    """Write ``skills_dir`` to the config file, preserving other lines."""
    env = dict(os.environ if env is None else env)
    path = config_path(env)
    value = str(directory)
    if '"' in value or "\n" in value:
        raise SkillpackError(f"skills directory path cannot contain quotes: {value!r}")
    new_line = f'skills_dir = "{value}"'
    lines: list[str] = []
    replaced = False
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("skills_dir"):
                if not replaced:
                    lines.append(new_line)
                    replaced = True
                # drop duplicate skills_dir lines
            else:
                lines.append(line)
    if not replaced:
        if not lines:
            lines = ["# skillpack configuration"]
        lines.append(new_line)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return load_config(env)
