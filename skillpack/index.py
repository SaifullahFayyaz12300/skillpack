"""Markdown index of a skills library: ``skillpack index [DIR]``.

``list`` names the skills, ``show`` details one, and ``catalog``
renders an HTML page; ``index`` renders the library as a Markdown
table that can be pasted into (or generated as) a README: every
skill's name, description, version, author, and recorded install
source when the lockfile has one, plus a status column so an
invalid skill is shown with its validation errors instead of
being silently dropped.

Output is deterministic: skills sort by name, no timestamp and
no local directory path is embedded, so regenerating an unchanged
library produces the identical file and a committed README index
only diffs when the library actually changes. Every piece of
user content is escaped for a table cell — pipes become ``\\|``,
newlines collapse to spaces, and backslashes, backticks, and
brackets are escaped — so a description can never break the
table or smuggle in Markdown of its own. Missing version, author,
or source values render as an em dash rather than an empty cell.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .core import list_skills
from .lockfile import read_lock

DEFAULT_INDEX_TITLE = "Skills"

_COLUMNS = ("Name", "Description", "Version", "Author", "Source",
            "Status")
_MISSING = "—"


def _cell(value: object) -> str:
    """Escape one piece of user content for a Markdown table cell."""
    text = str(value)
    # Newlines would end the table row; collapse every run of
    # whitespace that contains one to a single space.
    text = " ".join(text.splitlines())
    text = text.replace("\\", "\\\\")
    for char in ("|", "`", "[", "]"):
        text = text.replace(char, "\\" + char)
    return text.strip()


def _heading(title: str) -> str:
    """The index title as one safe heading line."""
    return " ".join(str(title).splitlines()).strip() or DEFAULT_INDEX_TITLE


@dataclass
class SkillIndexEntry:
    """One skill as it appears in the Markdown index."""

    name: str
    description: str = ""
    version: str | None = None
    author: str | None = None
    source: str | None = None
    ok: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "valid" if self.ok else "invalid"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "author": self.author,
            "source": self.source,
            "ok": self.ok,
            "status": self.status,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }

    def to_row(self) -> str:
        """This skill as one Markdown table row."""
        if self.ok:
            status = "valid"
            if self.warnings:
                status += f" ({len(self.warnings)} warning(s))"
        else:
            status = "invalid: " + "; ".join(self.errors)
        cells = [
            _cell(self.name),
            _cell(self.description),
            _cell(self.version) if self.version else _MISSING,
            _cell(self.author) if self.author else _MISSING,
            _cell(self.source) if self.source else _MISSING,
            _cell(status),
        ]
        return "| " + " | ".join(cells) + " |"


@dataclass
class SkillIndexReport:
    """A whole library ready to render as a Markdown index."""

    directory: Path
    title: str = DEFAULT_INDEX_TITLE
    skills: list[SkillIndexEntry] = field(default_factory=list)

    @property
    def summary(self) -> dict:
        return {
            "skills": len(self.skills),
            "valid": sum(1 for s in self.skills if s.ok),
            "invalid": sum(1 for s in self.skills if not s.ok),
        }

    def to_dict(self) -> dict:
        return {
            "directory": str(self.directory),
            "title": self.title,
            "summary": self.summary,
            "skills": [skill.to_dict() for skill in self.skills],
        }

    def to_markdown(self) -> str:
        """Render the index as a Markdown document."""
        summary = self.summary
        lines = [
            f"# {_heading(self.title)}",
            "",
            f"{summary['skills']} skill(s): {summary['valid']} valid, "
            f"{summary['invalid']} invalid.",
            "",
        ]
        if not self.skills:
            lines += ["_No skills found in this library yet._", ""]
            return "\n".join(lines)
        lines.append("| " + " | ".join(_COLUMNS) + " |")
        lines.append("| " + " | ".join("---" for _ in _COLUMNS) + " |")
        lines += [skill.to_row() for skill in self.skills]
        lines.append("")
        return "\n".join(lines)


def build_skill_index(directory: str | Path,
                      title: str | None = None) -> SkillIndexReport:
    """Collect the index entries for the skills in *directory*.

    Invalid folders are included with their validation errors —
    the index shows the library as it is. Hidden folders are
    skipped. The recorded install source comes from the lockfile
    when it has one for the skill. Skills sort by name, so the
    report (and the Markdown rendered from it) is deterministic.
    An empty library is an empty report, not an error; a missing
    directory raises :class:`~skillpack.core.SkillpackError`.
    """
    root = Path(directory).expanduser()
    # list_skills raises SkillpackError for a missing directory.
    infos = list_skills(root)
    lock = read_lock(root)
    entries = []
    for info in infos:
        if info.path.name.startswith("."):
            continue
        recorded = lock.get(info.name) or lock.get(info.path.name)
        entries.append(SkillIndexEntry(
            name=info.name,
            description=info.description,
            version=info.result.version,
            author=info.result.author,
            source=recorded.source if recorded else None,
            ok=info.result.ok,
            errors=list(info.result.errors),
            warnings=list(info.result.warnings),
        ))
    entries.sort(key=lambda entry: (entry.name.casefold(), entry.name))
    return SkillIndexReport(
        directory=root,
        title=title if title is not None else DEFAULT_INDEX_TITLE,
        skills=entries,
    )


def render_skill_index(directory: str | Path,
                       title: str | None = None) -> str:
    """The Markdown index for *directory* as a string."""
    return build_skill_index(directory, title=title).to_markdown()


def write_skill_index(directory: str | Path, output: str | Path,
                      title: str | None = None) -> Path:
    """Write the Markdown index for *directory* to *output*.

    Parent folders are created and an existing file is
    overwritten — regenerating the index is the normal flow.
    Returns the file written.
    """
    destination = Path(output).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_skill_index(directory, title=title),
                           encoding="utf-8")
    return destination
