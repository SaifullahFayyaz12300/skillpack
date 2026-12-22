"""HTML catalog of a skills library: ``skillpack catalog [DIR]``.

``list`` names the skills and ``show`` details one; ``catalog``
renders the whole library as a single self-contained HTML page
that can be opened in any browser or shared as one file: every
skill's name, description, version and author, declared tags,
validation status (errors and warnings included, so a broken
skill is visible instead of silently dropped), file and
``SKILL.md`` word counts, and its recorded install source when
the lockfile has one.

The page carries its own inline CSS and JavaScript — no
external assets, fonts, or network requests — with a search box
plus status and tag filters that narrow the cards in place.
Every piece of user content (title, names, descriptions, tags,
errors, sources) is HTML-escaped before it reaches the page, so
a description containing markup renders as text, never as HTML.
Output is deterministic: skills sort by name, filter tags sort
alphabetically, and no timestamp is embedded, so regenerating
an unchanged library produces the identical file.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from pathlib import Path

from .core import list_skills
from .stats import library_stats

DEFAULT_CATALOG_TITLE = "Skill catalog"

_STYLE = """\
:root { color-scheme: light dark; }
body { font-family: system-ui, sans-serif; margin: 2rem auto;
       max-width: 60rem; padding: 0 1rem; line-height: 1.45; }
.controls { display: flex; flex-wrap: wrap; gap: .5rem; margin: 1rem 0; }
.controls input, .controls select { font: inherit; padding: .4rem .6rem; }
.controls input { flex: 1 1 16rem; }
.card { border: 1px solid #8886; border-radius: .5rem;
        padding: 1rem; margin: .75rem 0; }
.card h2 { margin: 0 0 .25rem; font-size: 1.15rem; }
.meta, .counts, .source { color: #888; font-size: .9rem; }
.tag { border: 1px solid #8886; border-radius: 1rem;
       padding: 0 .5rem; font-size: .85rem; }
.status-valid { color: #1a7f37; font-weight: 600; }
.status-invalid { color: #cf222e; font-weight: 600; }
.errors { color: #cf222e; }
.warnings { color: #9a6700; }
[hidden] { display: none; }"""

_SCRIPT = """\
(function () {
  var search = document.getElementById("catalog-search");
  var status = document.getElementById("catalog-status");
  var tag = document.getElementById("catalog-tag");
  var count = document.getElementById("catalog-count");
  var empty = document.getElementById("catalog-empty");
  var cards = Array.prototype.slice.call(
    document.querySelectorAll(".card"));
  function apply() {
    var query = search.value.trim().toLowerCase();
    var shown = 0;
    cards.forEach(function (card) {
      var matches = (!query ||
                     card.dataset.search.indexOf(query) !== -1) &&
        (status.value === "all" || card.dataset.status === status.value) &&
        (tag.value === "all" ||
         (" " + card.dataset.tags + " ").indexOf(
           " " + tag.value + " ") !== -1);
      card.hidden = !matches;
      if (matches) { shown += 1; }
    });
    count.textContent = shown + " of " + cards.length + " skill(s) shown";
    empty.hidden = shown !== 0;
  }
  [search, status, tag].forEach(function (control) {
    control.addEventListener("input", apply);
    control.addEventListener("change", apply);
  });
  apply();
})();"""


def _esc(value: object) -> str:
    """HTML-escape one piece of user content, attributes included."""
    return html.escape(str(value), quote=True)


@dataclass
class CatalogEntry:
    """One skill as it appears in the catalog."""

    name: str
    description: str = ""
    version: str | None = None
    author: str | None = None
    tags: list[str] = field(default_factory=list)
    ok: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    files: int = 0
    words: int = 0
    source: str | None = None

    @property
    def status(self) -> str:
        return "valid" if self.ok else "invalid"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "author": self.author,
            "tags": list(self.tags),
            "ok": self.ok,
            "status": self.status,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "files": self.files,
            "words": self.words,
            "source": self.source,
        }


@dataclass
class CatalogReport:
    """A whole library ready to render as one HTML page."""

    directory: Path
    title: str = DEFAULT_CATALOG_TITLE
    skills: list[CatalogEntry] = field(default_factory=list)

    @property
    def summary(self) -> dict:
        return {
            "skills": len(self.skills),
            "valid": sum(1 for s in self.skills if s.ok),
            "invalid": sum(1 for s in self.skills if not s.ok),
            "tags": len(self.all_tags),
        }

    @property
    def all_tags(self) -> list[str]:
        """Distinct declared tags, alphabetical (case-insensitive)."""
        seen: dict[str, str] = {}
        for skill in self.skills:
            for tag in skill.tags:
                seen.setdefault(tag.casefold(), tag)
        return [seen[key] for key in sorted(seen)]

    def to_dict(self) -> dict:
        return {
            "directory": str(self.directory),
            "title": self.title,
            "summary": self.summary,
            "skills": [skill.to_dict() for skill in self.skills],
        }

    def to_html(self) -> str:
        """Render the catalog as one self-contained HTML document."""
        title = _esc(self.title)
        summary = self.summary
        lines = [
            "<!DOCTYPE html>",
            '<html lang="en">',
            "<head>",
            '<meta charset="utf-8">',
            '<meta name="viewport" '
            'content="width=device-width, initial-scale=1">',
            f"<title>{title}</title>",
            f"<style>\n{_STYLE}\n</style>",
            "</head>",
            "<body>",
            f"<h1>{title}</h1>",
            f"<p>{summary['skills']} skill(s): {summary['valid']} valid, "
            f"{summary['invalid']} invalid, "
            f"{summary['tags']} distinct tag(s).</p>",
            '<div class="controls">',
            '<input id="catalog-search" type="search" '
            'placeholder="Search name, description, tag, author..." '
            'aria-label="Search skills">',
            '<select id="catalog-status" aria-label="Filter by status">',
            '<option value="all">All statuses</option>',
            '<option value="valid">Valid</option>',
            '<option value="invalid">Invalid</option>',
            "</select>",
            '<select id="catalog-tag" aria-label="Filter by tag">',
            '<option value="all">All tags</option>',
        ]
        for tag in self.all_tags:
            lines.append(
                f'<option value="{_esc(tag.casefold())}">'
                f"{_esc(tag)}</option>")
        lines += [
            "</select>",
            "</div>",
            '<p id="catalog-count"></p>',
            '<p id="catalog-empty" hidden>No skills match.</p>',
        ]
        if not self.skills:
            lines.append("<p>No skills found in this library yet.</p>")
        lines += [self._card(skill) for skill in self.skills]
        lines += [
            f"<script>\n{_SCRIPT}\n</script>",
            "</body>",
            "</html>",
            "",
        ]
        return "\n".join(lines)

    @staticmethod
    def _card(skill: CatalogEntry) -> str:
        searchable = " ".join([
            skill.name, skill.description, skill.version or "",
            skill.author or "", " ".join(skill.tags), skill.status,
            skill.source or "",
        ]).casefold()
        tags = " ".join(tag.casefold() for tag in skill.tags)
        parts = [
            f'<article class="card" data-status="{skill.status}" '
            f'data-tags="{_esc(tags)}" '
            f'data-search="{_esc(searchable)}">',
            f"<h2>{_esc(skill.name)}</h2>",
        ]
        if skill.description:
            parts.append(f"<p>{_esc(skill.description)}</p>")
        meta = []
        if skill.version:
            meta.append(f"version {_esc(skill.version)}")
        if skill.author:
            meta.append(f"by {_esc(skill.author)}")
        meta.append(
            f'<span class="status-{skill.status}">{skill.status}</span>')
        parts.append(f'<p class="meta">{" · ".join(meta)}</p>')
        if skill.tags:
            chips = " ".join(
                f'<span class="tag">{_esc(tag)}</span>'
                for tag in skill.tags)
            parts.append(f"<p>{chips}</p>")
        parts.append(
            f'<p class="counts">{skill.files} file(s), '
            f"{skill.words} word(s) of instructions</p>")
        if skill.source:
            parts.append(
                f'<p class="source">source: {_esc(skill.source)}</p>')
        if skill.errors:
            items = "".join(f"<li>{_esc(error)}</li>"
                            for error in skill.errors)
            parts.append(f'<ul class="errors">{items}</ul>')
        if skill.warnings:
            items = "".join(f"<li>{_esc(warning)}</li>"
                            for warning in skill.warnings)
            parts.append(f'<ul class="warnings">{items}</ul>')
        parts.append("</article>")
        return "\n".join(parts)


def build_catalog(directory: str | Path,
                  title: str | None = None) -> CatalogReport:
    """Collect the catalog entries for the skills in *directory*.

    Invalid folders are included with their validation errors —
    the catalog shows the library as it is. Hidden folders are
    skipped. Skills sort by name, so the report (and the page
    rendered from it) is deterministic. An empty library is an
    empty report, not an error; a missing directory raises
    :class:`~skillpack.core.SkillpackError`.
    """
    root = Path(directory).expanduser()
    # library_stats raises SkillpackError for a missing directory
    # and supplies file/word counts plus the recorded source.
    measured = {skill.path: skill
                for skill in library_stats(root).skills}
    entries = []
    for info in list_skills(root):
        if info.path.name.startswith("."):
            continue
        stats = measured.get(info.path)
        entries.append(CatalogEntry(
            name=info.name,
            description=info.description,
            version=info.result.version,
            author=info.result.author,
            tags=info.tags,
            ok=info.result.ok,
            errors=list(info.result.errors),
            warnings=list(info.result.warnings),
            files=stats.files if stats else 0,
            words=stats.skill_md_words if stats else 0,
            source=stats.source if stats else None,
        ))
    entries.sort(key=lambda entry: (entry.name.casefold(), entry.name))
    return CatalogReport(
        directory=root,
        title=title if title is not None else DEFAULT_CATALOG_TITLE,
        skills=entries,
    )


def render_catalog(directory: str | Path,
                   title: str | None = None) -> str:
    """The catalog page for *directory* as an HTML string."""
    return build_catalog(directory, title=title).to_html()


def write_catalog(directory: str | Path, output: str | Path,
                  title: str | None = None) -> Path:
    """Write the catalog page for *directory* to *output*.

    Parent folders are created and an existing file is
    overwritten — regenerating the catalog is the normal flow.
    Returns the file written.
    """
    destination = Path(output).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_catalog(directory, title=title),
                           encoding="utf-8")
    return destination
