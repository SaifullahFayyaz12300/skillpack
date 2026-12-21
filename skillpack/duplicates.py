"""Near-duplicate detection: ``skillpack duplicates [DIR]``.

``related`` recommends skills that go together; ``duplicates``
answers the opposite library-hygiene question — "did I install
the same skill twice under two names, or two skills so alike
that one is redundant?" Every pair of installed skills is
compared three ways, strongest evidence first:

* **Exact body** (reason ``exact-body``, similarity 1.0): the
  SHA-256 hash of the normalised ``SKILL.md`` body — the text
  after the frontmatter, line endings unified, trailing
  whitespace stripped per line, blank lines at the edges
  removed — is identical. Frontmatter (name, description, tags)
  may differ; the instructions themselves are the same.
* **Similar description** (reason ``similar-description``) and
  **similar body** (reason ``similar-body``): token-set Jaccard
  similarity at or above the threshold (default 0.8). Text is
  case-folded and split into alphanumeric word tokens; the
  score is ``|shared tokens| / |all distinct tokens|``, so 1.0
  means the same vocabulary and 0.0 means no word in common.
  Token sets ignore word order and repetition, which keeps the
  score transparent and stable for short descriptions and
  instruction bodies alike.

A pair is reported once, with every reason that applies (an
exact body supersedes ``similar-body``, which it implies), its
overall similarity (the strongest signal), and both component
scores. Pairs are also grouped into connected clusters — three
copies of one skill form one group of three, not just three
pairs — so the cleanup decision is visible at a glance. Empty
bodies and empty descriptions never match: two blank skills are
unfinished, not duplicates of each other. Read-only: nothing is
written and nothing is fetched. Invalid folders still take part
(their body and description are still theirs, as in
``tags``/``related``); folders without a ``SKILL.md`` have
nothing to compare and are skipped, as are hidden folders.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

from .core import SkillpackError, list_skills
from .frontmatter import FrontmatterError, parse_frontmatter
from .validate import SKILL_FILENAME

DEFAULT_THRESHOLD = 0.8

_TOKEN_RE = re.compile(r"[^\W_]+")


def _tokens(text: str) -> set[str]:
    """Case-folded alphanumeric word tokens in *text*."""
    return set(_TOKEN_RE.findall(text.casefold()))


def _jaccard(left: set[str], right: set[str]) -> float:
    """Token-set Jaccard similarity; empty text matches nothing."""
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _normalise_body(body: str) -> str:
    """Body text with cosmetic whitespace differences removed."""
    lines = [line.rstrip() for line in body.replace("\r\n", "\n")
             .replace("\r", "\n").split("\n")]
    return "\n".join(lines).strip("\n").strip()


def _body_of(skill_dir: Path) -> str | None:
    """The ``SKILL.md`` body in *skill_dir*, or ``None`` if absent.

    When the frontmatter does not parse, the whole file is the
    body (as in ``show --body``) — a broken skill can still be a
    duplicate of another broken skill.
    """
    skill_file = skill_dir / SKILL_FILENAME
    if not skill_file.is_file():
        return None
    text = skill_file.read_text(encoding="utf-8", errors="replace")
    try:
        _fields, body = parse_frontmatter(text)
    except FrontmatterError:
        body = text
    return _normalise_body(body)


@dataclass
class DuplicatePair:
    """Two skills judged duplicates, with score and reasons."""

    skills: list[str]
    similarity: float
    reasons: list[str] = field(default_factory=list)
    description_similarity: float = 0.0
    body_similarity: float = 0.0

    def to_dict(self) -> dict:
        return {
            "skills": list(self.skills),
            "similarity": round(self.similarity, 4),
            "reasons": list(self.reasons),
            "description_similarity": round(
                self.description_similarity, 4),
            "body_similarity": round(self.body_similarity, 4),
        }


@dataclass
class DuplicateReport:
    """Near-duplicate pairs (and their groups) in one directory."""

    directory: Path
    threshold: float = DEFAULT_THRESHOLD
    skills: int = 0
    pairs: list[DuplicatePair] = field(default_factory=list)

    @property
    def any_duplicates(self) -> bool:
        return bool(self.pairs)

    @property
    def groups(self) -> list[list[str]]:
        """Connected clusters of duplicate skills, names sorted.

        A skill appearing in several pairs joins all of them into
        one group; groups sort by size descending, then by first
        name, so the biggest cleanup comes first.
        """
        parent: dict[str, str] = {}

        def find(name: str) -> str:
            parent.setdefault(name, name)
            while parent[name] != name:
                parent[name] = parent[parent[name]]
                name = parent[name]
            return name

        for pair in self.pairs:
            left, right = pair.skills
            parent[find(left)] = find(right)
        clusters: dict[str, list[str]] = {}
        for name in parent:
            clusters.setdefault(find(name), []).append(name)
        groups = [sorted(names) for names in clusters.values()]
        groups.sort(key=lambda names: (-len(names), names[0]))
        return groups

    @property
    def summary(self) -> dict:
        return {
            "skills": self.skills,
            "pairs": len(self.pairs),
            "groups": len(self.groups),
            "exact_body": sum(1 for pair in self.pairs
                              if "exact-body" in pair.reasons),
        }

    def to_dict(self) -> dict:
        return {
            "directory": str(self.directory),
            "threshold": self.threshold,
            "summary": self.summary,
            "pairs": [pair.to_dict() for pair in self.pairs],
            "groups": self.groups,
        }


@dataclass
class _SkillText:
    name: str
    description_tokens: set[str]
    body_tokens: set[str]
    body_hash: str | None


def find_duplicates(directory: str | Path,
                    threshold: float = DEFAULT_THRESHOLD
                    ) -> DuplicateReport:
    """Find near-duplicate skills installed in *directory*.

    Comparison is documented in the module docstring: identical
    normalised-body hash (``exact-body``), or description/body
    token-set Jaccard similarity at or above *threshold*
    (``similar-description`` / ``similar-body``). Pairs sort by
    similarity descending, ties by name. No duplicates is an
    empty report, not an error.

    *threshold* must lie in ``(0, 1]`` and *directory* must
    exist, else :class:`~skillpack.core.SkillpackError` is
    raised.
    """
    if (not isinstance(threshold, (int, float))
            or isinstance(threshold, bool)
            or not math.isfinite(threshold)
            or not 0 < threshold <= 1):
        raise SkillpackError(
            f"threshold must be greater than 0 and at most 1, "
            f"got {threshold!r}")
    root = Path(directory).expanduser()
    # list_skills raises SkillpackError for a missing directory.
    texts: list[_SkillText] = []
    for info in list_skills(root):
        if info.path.name.startswith("."):
            continue
        body = _body_of(info.path)
        if body is None:
            continue
        texts.append(_SkillText(
            name=info.path.name,
            description_tokens=_tokens(info.description),
            body_tokens=_tokens(body),
            body_hash=(hashlib.sha256(body.encode("utf-8")).hexdigest()
                       if body else None),
        ))

    pairs: list[DuplicatePair] = []
    for left, right in combinations(texts, 2):
        description_similarity = _jaccard(left.description_tokens,
                                          right.description_tokens)
        body_similarity = _jaccard(left.body_tokens, right.body_tokens)
        exact = (left.body_hash is not None
                 and left.body_hash == right.body_hash)
        reasons: list[str] = []
        if exact:
            reasons.append("exact-body")
        if description_similarity >= threshold:
            reasons.append("similar-description")
        if not exact and body_similarity >= threshold:
            reasons.append("similar-body")
        if not reasons:
            continue
        similarity = 1.0 if exact else max(description_similarity,
                                           body_similarity)
        pairs.append(DuplicatePair(
            skills=[left.name, right.name],
            similarity=similarity,
            reasons=reasons,
            description_similarity=description_similarity,
            body_similarity=body_similarity,
        ))
    pairs.sort(key=lambda pair: (-pair.similarity, pair.skills))
    return DuplicateReport(directory=root, threshold=float(threshold),
                           skills=len(texts), pairs=pairs)
