"""Tag census: which finding-aid tags a skills directory declares.

``list`` shows each skill's tags one skill at a time and ``search``
matches a tag you already know; ``tags`` is the library-wide view —
every distinct tag with how many installed skills declare it (and
which ones), plus how many skills declare no tags at all, so gaps
and near-duplicate spellings are visible at a glance. Read-only:
nothing is written and nothing is fetched.

Tags are counted case-insensitively, matching validation's
de-duplication: ``Video`` on one skill and ``video`` on another are
one tag with two skills, displayed in the spelling first met (skills
are scanned in folder-name order). Invalid folders are counted too —
a broken skill's declared tags are still its tags — and named in the
summary's invalid count so the census never silently includes them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .core import list_skills


@dataclass
class TagCount:
    """One distinct tag and the skills declaring it."""

    tag: str
    skills: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.skills)

    def to_dict(self) -> dict:
        return {"tag": self.tag, "count": self.count,
                "skills": list(self.skills)}


@dataclass
class TagReport:
    """Tag census for a whole skills directory."""

    directory: Path
    tags: list[TagCount]
    untagged: list[str] = field(default_factory=list)
    skills: int = 0
    invalid: int = 0

    @property
    def tagged(self) -> int:
        return self.skills - len(self.untagged)

    @property
    def summary(self) -> dict:
        return {
            "skills": self.skills,
            "tagged": self.tagged,
            "untagged": len(self.untagged),
            "distinct_tags": len(self.tags),
            "invalid": self.invalid,
        }

    def to_dict(self) -> dict:
        return {
            "directory": str(self.directory),
            "summary": self.summary,
            "tags": [entry.to_dict() for entry in self.tags],
            "untagged": list(self.untagged),
        }


def library_tags(directory: str | Path) -> TagReport:
    """Count declared tags across every skill folder in *directory*.

    Entries sort by count descending, then tag name ascending
    (case-insensitively), so the library's main topics come first
    and ties are stable. A skill declaring the same tag twice (in
    any casing) counts once. Raises
    :class:`~skillpack.core.SkillpackError` when *directory* is not
    a directory.
    """
    root = Path(directory).expanduser()
    by_key: dict[str, TagCount] = {}
    untagged: list[str] = []
    skills = 0
    invalid = 0
    for info in list_skills(root):
        skills += 1
        if not info.result.ok:
            invalid += 1
        declared = info.tags
        if not declared:
            untagged.append(info.name)
            continue
        seen: set[str] = set()
        for tag in declared:
            key = tag.casefold()
            if key in seen:
                continue
            seen.add(key)
            entry = by_key.get(key)
            if entry is None:
                entry = by_key[key] = TagCount(tag=tag)
            entry.skills.append(info.name)
    entries = sorted(by_key.values(),
                     key=lambda e: (-e.count, e.tag.casefold(), e.tag))
    return TagReport(directory=root, tags=entries, untagged=untagged,
                     skills=skills, invalid=invalid)
