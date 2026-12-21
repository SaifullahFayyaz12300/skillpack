"""Local registry index: search skills you know about, offline.

``skillpack find`` searches GitHub. ``skillpack search`` searches what
is already within reach: the skills installed in your skills directory
plus a local registry index — a JSON file listing skills you (or your
team) curate, each with the source ``skillpack install`` understands.

Index format (a JSON list, or an object with a ``skills`` list)::

    [
      {
        "name": "credit-saver",
        "description": "Spend fewer generation credits per finished shot.",
        "source": "github:SaifullahFayyaz12300/filmmaking-skills/skills/credit-saver",
        "version": "0.1.0",
        "author": "Saifullah Fayyaz",
        "tags": ["video", "budget"]
      }
    ]

Only ``name`` and ``description`` are required; ``source`` is what
makes an entry installable. Build an index from a folder of skills
with :func:`build_index` (``skillpack registry build``), then share
the file however you like — it is just JSON, no server involved.
Entries built from skill folders carry the ``tags`` declared in each
``SKILL.md`` frontmatter, so tag search works for a locally built
index exactly as it does for a hand-written one; installed skills
surface their declared tags the same way.

The default index lives next to the config file
(``~/.config/skillpack/registry.json``); ``$SKILLPACK_REGISTRY``
overrides the path. A missing default index is fine — search then
covers installed skills only. An explicitly named index that is
missing or malformed is an error, because silently searching less
than asked is how skills get "lost".
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import config_path
from .core import SkillpackError, list_skills

REGISTRY_FILENAME = "registry.json"


@dataclass
class RegistryEntry:
    """One searchable skill: from the index, or already installed."""

    name: str
    description: str
    source: str | None = None
    version: str | None = None
    author: str | None = None
    tags: list[str] = field(default_factory=list)
    installed: bool = False
    score: int = 0

    @property
    def install_hint(self) -> str | None:
        if self.installed or not self.source:
            return None
        return f"skillpack install {self.source}"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "source": self.source,
            "version": self.version,
            "author": self.author,
            "tags": list(self.tags),
            "installed": self.installed,
            "install_hint": self.install_hint,
            "score": self.score,
        }


def registry_path(env: dict | None = None) -> Path:
    """Where the default registry index lives."""
    env = os.environ if env is None else env
    explicit = env.get("SKILLPACK_REGISTRY")
    if explicit:
        return Path(explicit).expanduser()
    return config_path(env).parent / REGISTRY_FILENAME


def _entry_from_raw(raw: object, where: str) -> RegistryEntry:
    if not isinstance(raw, dict):
        raise SkillpackError(f"{where}: registry entries must be objects")
    name = raw.get("name")
    description = raw.get("description")
    if not isinstance(name, str) or not name.strip():
        raise SkillpackError(f"{where}: registry entry is missing a name")
    if not isinstance(description, str) or not description.strip():
        raise SkillpackError(
            f"{where}: registry entry {name!r} is missing a description")
    tags = raw.get("tags") or []
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise SkillpackError(
            f"{where}: registry entry {name!r} has non-string tags")
    for key in ("source", "version", "author"):
        if raw.get(key) is not None and not isinstance(raw[key], str):
            raise SkillpackError(
                f"{where}: registry entry {name!r} has a non-string {key}")
    return RegistryEntry(
        name=name.strip(),
        description=description.strip(),
        source=raw.get("source"),
        version=raw.get("version"),
        author=raw.get("author"),
        tags=[t.strip() for t in tags if t.strip()],
    )


def load_index(path: str | Path) -> list[RegistryEntry]:
    """Load and validate a registry index file."""
    index = Path(path).expanduser()
    if not index.is_file():
        raise SkillpackError(f"registry index not found: {index}")
    try:
        data = json.loads(index.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SkillpackError(f"cannot read registry index {index}: {exc}") from exc
    if isinstance(data, dict):
        data = data.get("skills")
    if not isinstance(data, list):
        raise SkillpackError(
            f"{index}: registry index must be a JSON list of entries "
            "(or an object with a 'skills' list)")
    entries = [_entry_from_raw(raw, str(index)) for raw in data]
    seen: set[str] = set()
    for entry in entries:
        if entry.name in seen:
            raise SkillpackError(
                f"{index}: duplicate registry entry {entry.name!r}")
        seen.add(entry.name)
    return entries


def installed_entries(directory: str | Path) -> list[RegistryEntry]:
    """Searchable entries for the valid skills in *directory*."""
    entries = []
    for skill in list_skills(directory):
        if not skill.result.ok:
            continue
        entries.append(RegistryEntry(
            name=skill.name,
            description=skill.description,
            source=str(skill.path),
            version=skill.result.version,
            author=skill.result.author,
            tags=list(skill.result.tags),
            installed=True,
        ))
    return entries


def build_index(directory: str | Path,
                source_prefix: str | None = None) -> list[RegistryEntry]:
    """Build index entries from a folder of skill folders.

    With *source_prefix* (e.g. ``github:owner/repo/skills``) each
    entry's source becomes ``<prefix>/<folder>`` so the index is
    installable by other people; without it, sources are local paths.
    Invalid skills are refused, not silently skipped — an index that
    quietly drops a skill is worse than no index.
    """
    entries = []
    for skill in list_skills(directory):
        if not skill.result.ok:
            problems = "; ".join(skill.result.errors)
            raise SkillpackError(
                f"cannot index invalid skill {skill.path}: {problems}")
        source = (f"{source_prefix.rstrip('/')}/{skill.path.name}"
                  if source_prefix else str(skill.path))
        entries.append(RegistryEntry(
            name=skill.name,
            description=skill.description,
            source=source,
            version=skill.result.version,
            author=skill.result.author,
            tags=list(skill.result.tags),
        ))
    if not entries:
        raise SkillpackError(f"no skills found in {directory}")
    return sorted(entries, key=lambda e: e.name)


def write_index(entries: list[RegistryEntry], path: str | Path) -> Path:
    """Write *entries* as a registry index JSON file."""
    index = Path(path).expanduser()
    index.parent.mkdir(parents=True, exist_ok=True)
    payload = [
        {key: value for key, value in entry.to_dict().items()
         if key not in ("installed", "install_hint", "score")
         and value not in (None, [])}
        for entry in entries
    ]
    index.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return index


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def _score(entry: RegistryEntry, query: str, tokens: list[str]) -> int | None:
    """Rank *entry* against the query; None means no match.

    Every query token must match somewhere (name, tags, or
    description) — AND semantics, so adding words narrows the search
    the way people expect. Name matches outrank tag matches, which
    outrank description matches.
    """
    name_tokens = _tokens(entry.name)
    tag_tokens = [t for tag in entry.tags for t in _tokens(tag)]
    description_tokens = _tokens(entry.description)
    score = 0
    if entry.name.lower() == query.lower():
        score += 100
    elif query.lower() in entry.name.lower():
        score += 50
    for token in tokens:
        if token in name_tokens:
            score += 40
        elif any(token in part for part in name_tokens):
            score += 25
        elif token in tag_tokens:
            score += 30
        elif token in description_tokens:
            score += 10
        elif any(token in part for part in description_tokens):
            score += 5
        else:
            return None
    return score


def search(query: str, *, directory: str | Path | None = None,
           index: str | Path | None = None, limit: int = 20,
           env: dict | None = None) -> list[RegistryEntry]:
    """Search installed skills plus a registry index, best first.

    *directory* is the skills directory to include as installed
    (skipped when None or missing). *index* names an index file
    explicitly; when omitted, the default index is used if it exists.
    An installed skill shadows an index entry of the same name — you
    already have it, so the result says so instead of offering to
    install it again.
    """
    tokens = _tokens(query)
    if not tokens:
        raise SkillpackError("search needs at least one word to look for")
    entries: list[RegistryEntry] = []
    if directory is not None and Path(directory).expanduser().is_dir():
        entries.extend(installed_entries(directory))
    installed_names = {entry.name for entry in entries}
    if index is not None:
        index_entries = load_index(index)
    else:
        default = registry_path(env)
        index_entries = load_index(default) if default.is_file() else []
    entries.extend(e for e in index_entries if e.name not in installed_names)

    results = []
    for entry in entries:
        score = _score(entry, query.strip(), tokens)
        if score is not None:
            entry.score = score
            results.append(entry)
    results.sort(key=lambda e: (-e.score, e.name))
    return results[:limit] if limit > 0 else results
