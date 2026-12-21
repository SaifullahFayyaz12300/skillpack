"""Related-skill recommendations: ``skillpack related NAME``.

``list`` names every skill, ``tags`` censuses declared tags, and
``graph`` shows references; ``related`` answers the discovery
question — "I use this skill, what else in my library goes with
it?" — by scoring every other installed skill against the named
one from three transparent signals, strongest first:

* **Shared declared tags** (10 points each, matched
  case-insensitively as in ``tags``): an author-declared topic is
  the strongest evidence two skills belong together.
* **Direct references** (8 points per direction, using exactly
  ``graph``'s definition of a reference): the named skill's
  instructions point at the candidate, the candidate points at
  the named skill, or both (16 points).
* **Shared description keywords** (1 point each, capped at 5):
  meaningful words both descriptions use, with common stopwords
  and generic skill vocabulary removed. The cap keeps a long,
  wordy description from outranking a shared tag.

Every recommendation carries its score and the reasons behind it
(shared tags, reference directions, shared words), so the ranking
is auditable rather than a black box. Ties break by name, the
named skill never recommends itself, and skills scoring zero are
left out — no match is an empty list, not an error. Read-only:
nothing is written and nothing is fetched. Invalid folders still
take part (their declared tags, description, and references are
still theirs, as in ``tags``/``graph``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .core import SkillpackError, list_skills
from .graph import skill_graph

TAG_WEIGHT = 10
REFERENCE_WEIGHT = 8
KEYWORD_WEIGHT = 1
KEYWORD_CAP = 5
DEFAULT_LIMIT = 10

_WORD_RE = re.compile(r"[a-z0-9]+")

# Words that carry no topical signal in a skill description:
# ordinary English glue plus the generic vocabulary nearly every
# description uses ("use this skill when..."). Anything topical —
# "captions", "budget", "invoice" — is kept.
_STOPWORDS = frozenset("""
a about above after again all also am an and any are as at be
because been before being below between both but by can cannot
could did do does doing down during each few for from further
get got had has have having he her here hers him his how i if
in into is it its itself just like me more most my no nor not
now of off on once only or other our ours out over own same she
should so some such than that the their theirs them then there
these they this those through to too under until up use used
useful uses using very was we were what when where which while
who whom why will with within without would you your yours
skill skills assistant help helps helping make makes making
""".split())


def _keywords(description: str) -> set[str]:
    """Meaningful description words: lowercase, 3+ chars, no stopwords."""
    return {word for word in _WORD_RE.findall(description.casefold())
            if len(word) >= 3 and word not in _STOPWORDS}


@dataclass
class RelatedSkill:
    """One recommended skill, its score, and why it scored."""

    name: str
    score: int
    shared_tags: list[str] = field(default_factory=list)
    # Reference directions between the named skill and this one:
    # "outgoing" (named -> this), "incoming" (this -> named).
    references: list[str] = field(default_factory=list)
    shared_words: list[str] = field(default_factory=list)

    @property
    def reasons(self) -> list[str]:
        """Human-readable score breakdown, strongest signal first."""
        reasons = []
        if self.shared_tags:
            reasons.append(
                f"shared tag(s): {', '.join(self.shared_tags)} "
                f"(+{TAG_WEIGHT * len(self.shared_tags)})")
        for direction in self.references:
            label = ("referenced by it" if direction == "outgoing"
                     else "references it")
            reasons.append(f"{label} (+{REFERENCE_WEIGHT})")
        if self.shared_words:
            points = min(KEYWORD_CAP, KEYWORD_WEIGHT * len(self.shared_words))
            reasons.append(
                f"shared word(s): {', '.join(self.shared_words)} "
                f"(+{points})")
        return reasons

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "score": self.score,
            "shared_tags": list(self.shared_tags),
            "references": list(self.references),
            "shared_words": list(self.shared_words),
            "reasons": self.reasons,
        }


@dataclass
class RelatedReport:
    """Ranked related skills for one named skill."""

    directory: Path
    name: str
    related: list[RelatedSkill] = field(default_factory=list)
    limit: int = DEFAULT_LIMIT

    def to_dict(self) -> dict:
        return {
            "directory": str(self.directory),
            "name": self.name,
            "limit": self.limit,
            "related": [entry.to_dict() for entry in self.related],
        }


def related_skills(directory: str | Path, name: str,
                   limit: int = DEFAULT_LIMIT) -> RelatedReport:
    """Recommend skills in *directory* related to the skill *name*.

    Scoring is documented in the module docstring: shared tags
    (10 each), direct references either way (8 per direction,
    ``graph``'s definition), shared description keywords (1 each,
    capped at 5). Results sort by score descending, ties by name;
    the named skill is excluded and zero scores are dropped.
    *limit* caps how many recommendations are returned.

    *name* must be a plain folder name, as in ``show``; a
    path-like name, an unknown name, a missing *directory*, or a
    *limit* below 1 raises :class:`~skillpack.core.SkillpackError`.
    """
    if not name or name in {".", ".."} or Path(name).name != name:
        raise SkillpackError(
            f"{name!r} is not a skill name — pass the folder name of an "
            "installed skill, not a path")
    if limit < 1:
        raise SkillpackError(f"limit must be at least 1, got {limit}")
    root = Path(directory).expanduser()
    # list_skills raises SkillpackError for a missing directory.
    infos = [info for info in list_skills(root)
             if not info.path.name.startswith(".")]
    by_folder = {info.path.name: info for info in infos}
    target = by_folder.get(name)
    if target is None:
        raise SkillpackError(f"no installed skill {name!r} in {root}")

    target_tags = {tag.casefold(): tag for tag in target.tags}
    target_words = _keywords(target.description)

    node = next((s for s in skill_graph(root).skills if s.name == name),
                None)
    outgoing = set(node.references) if node else set()
    incoming = set(node.referenced_by) if node else set()

    related: list[RelatedSkill] = []
    for info in infos:
        candidate = info.path.name
        if candidate == name:
            continue
        shared_tags = sorted(
            (target_tags[tag.casefold()] for tag in info.tags
             if tag.casefold() in target_tags),
            key=lambda tag: (tag.casefold(), tag))
        references = []
        if candidate in outgoing:
            references.append("outgoing")
        if candidate in incoming:
            references.append("incoming")
        shared_words = sorted(target_words & _keywords(info.description))
        score = (TAG_WEIGHT * len(shared_tags)
                 + REFERENCE_WEIGHT * len(references)
                 + min(KEYWORD_CAP, KEYWORD_WEIGHT * len(shared_words)))
        if score:
            related.append(RelatedSkill(
                name=candidate, score=score, shared_tags=shared_tags,
                references=references, shared_words=shared_words))
    related.sort(key=lambda entry: (-entry.score, entry.name))
    return RelatedReport(directory=root, name=name,
                         related=related[:limit], limit=limit)
