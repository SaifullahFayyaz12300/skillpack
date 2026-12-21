"""Find and install skills from GitHub.

Two operations, both over plain HTTPS with the standard library only:

- :func:`find_skills` searches GitHub repositories for skill packs matching
  a keyword (repository search — name, description, and topics; GitHub code
  search needs authentication, so it is deliberately not used).
- :func:`install_from_github` downloads a repository tarball and installs
  one skill folder from it, validating before anything lands on disk.

Install specs look like::

    github:user/repo                  # repo root is the skill, or the repo
                                      # contains exactly one skill
    github:user/repo/skills/my-skill # a skill folder inside the repo
    github:user/repo@v1.2.0           # pin a branch, tag, or commit

Set ``GITHUB_TOKEN`` in the environment to raise GitHub's API rate limit;
it is optional and only sent to ``api.github.com``.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import __version__
from .core import DEFAULT_SKILLS_DIR, SkillpackError, install_skill
from .frontmatter import FrontmatterError, parse_frontmatter, text_field
from .validate import SKILL_FILENAME

API_BASE = "https://api.github.com"
CODELOAD_BASE = "https://codeload.github.com"
SPEC_PREFIX = "github:"

# A fetcher takes a URL and returns the response body. Tests inject a fake;
# the default talks to the real GitHub over HTTPS.
Fetcher = Callable[[str], bytes]

_OWNER_REPO_RE = re.compile(r"^[\w.-]+$")


@dataclass(frozen=True)
class GitHubSource:
    """A parsed ``github:owner/repo[/path][@ref]`` install spec."""

    owner: str
    repo: str
    path: str = ""  # skill folder inside the repo; "" means repo root
    ref: str | None = None  # branch, tag, or commit; None = default branch

    @property
    def spec(self) -> str:
        text = f"{SPEC_PREFIX}{self.owner}/{self.repo}"
        if self.path:
            text += f"/{self.path}"
        if self.ref:
            text += f"@{self.ref}"
        return text

    @property
    def tarball_url(self) -> str:
        if self.ref:
            ref = urllib.parse.quote(self.ref, safe="")
            return f"{CODELOAD_BASE}/{self.owner}/{self.repo}/tar.gz/{ref}"
        # The API tarball endpoint redirects to the default branch archive.
        return f"{API_BASE}/repos/{self.owner}/{self.repo}/tarball"


FIND_SORTS = ("stars", "updated", "best-match")


@dataclass(frozen=True)
class RepoResult:
    """One repository returned by :func:`find_skills`.

    The fields after ``default_branch`` mirror extra data GitHub's
    repository-search payload already carries; they default to empty
    so older constructions (and payloads missing them) keep working.
    ``updated_at``/``pushed_at`` are ISO-8601 timestamps as GitHub
    sends them, ``topics`` the repository's topic labels, and
    ``license`` the SPDX identifier when GitHub reports one.
    """

    full_name: str  # "owner/repo"
    description: str
    stars: int
    url: str
    default_branch: str
    updated_at: str = ""
    pushed_at: str = ""
    topics: tuple[str, ...] = ()
    language: str = ""
    license: str = ""

    @property
    def install_hint(self) -> str:
        return f"skillpack install {SPEC_PREFIX}{self.full_name}"

    def to_dict(self) -> dict:
        """JSON-ready dict, including the install command hint."""
        return {
            "full_name": self.full_name,
            "description": self.description,
            "stars": self.stars,
            "url": self.url,
            "default_branch": self.default_branch,
            "updated_at": self.updated_at,
            "pushed_at": self.pushed_at,
            "topics": list(self.topics),
            "language": self.language,
            "license": self.license,
            "install_hint": self.install_hint,
        }


def is_github_spec(source: str) -> bool:
    """True if *source* is a ``github:...`` install spec."""
    return source.startswith(SPEC_PREFIX)


def parse_github_source(spec: str) -> GitHubSource:
    """Parse ``github:owner/repo[/path][@ref]`` or raise SkillpackError."""
    if not is_github_spec(spec):
        raise SkillpackError(f"not a GitHub source (expected github:...): {spec}")
    rest = spec[len(SPEC_PREFIX) :].strip().strip("/")
    ref = None
    if "@" in rest:
        rest, _, ref = rest.rpartition("@")
        ref = ref.strip() or None
        if ref is None:
            raise SkillpackError(f"empty ref in GitHub source: {spec}")
    parts = [part for part in rest.split("/") if part]
    if len(parts) < 2:
        raise SkillpackError(
            f"GitHub source must look like github:owner/repo[/path][@ref]: {spec}"
        )
    owner, repo, path_parts = parts[0], parts[1], parts[2:]
    for label, value in (("owner", owner), ("repo", repo)):
        if not _OWNER_REPO_RE.match(value):
            raise SkillpackError(f"invalid GitHub {label} in source: {spec}")
    if any(part in (".", "..") for part in path_parts):
        raise SkillpackError(f"invalid path in GitHub source: {spec}")
    return GitHubSource(owner=owner, repo=repo, path="/".join(path_parts), ref=ref)


def _fetch(url: str) -> bytes:
    """GET *url* and return the body, translating HTTP errors."""
    headers = {
        "User-Agent": f"skillpack/{__version__}",
        "Accept": "application/vnd.github+json",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith(API_BASE):
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise SkillpackError(f"not found on GitHub: {url}") from exc
        if exc.code in (403, 429):
            raise SkillpackError(
                "GitHub rate limit hit — wait a while, or set GITHUB_TOKEN "
                "to raise the limit"
            ) from exc
        raise SkillpackError(f"GitHub request failed ({exc.code}): {url}") from exc
    except urllib.error.URLError as exc:
        raise SkillpackError(f"could not reach GitHub: {exc.reason}") from exc


def find_skills(
    keyword: str,
    limit: int = 10,
    sort: str = "stars",
    min_stars: int = 0,
    fetch: Fetcher | None = None,
) -> list[RepoResult]:
    """Search GitHub for skill-pack repositories matching *keyword*.

    The query asks GitHub for repositories mentioning both the keyword
    and "skill" in their name, description, or topics — that is where
    skill packs declare themselves.

    *sort* is one of ``"stars"`` (default, most-starred first),
    ``"updated"`` (most recently updated first), or ``"best-match"``
    (GitHub's relevance ranking, sent as no ``sort`` parameter at
    all — that is how the API spells it). *min_stars* drops
    repositories below that star count: it is sent as a
    ``stars:>=N`` search qualifier so the limit is spent on
    qualifying repositories, and re-checked client-side so the
    contract holds whatever the response contains. *limit* is capped
    at 100, GitHub's per-page maximum.
    """
    keyword = keyword.strip()
    if not keyword:
        raise SkillpackError("give a keyword to search for, e.g. skillpack find captions")
    if sort not in FIND_SORTS:
        raise SkillpackError(
            f"invalid sort {sort!r} (choose from: {', '.join(FIND_SORTS)})"
        )
    if limit < 1:
        raise SkillpackError(f"--limit must be at least 1 (got {limit})")
    if min_stars < 0:
        raise SkillpackError(f"--min-stars must be at least 0 (got {min_stars})")
    limit = min(limit, 100)
    query = f"{keyword} skill in:name,description,topics"
    if min_stars > 0:
        query += f" stars:>={min_stars}"
    url = f"{API_BASE}/search/repositories?q={urllib.parse.quote(query)}"
    if sort != "best-match":
        url += f"&sort={sort}&order=desc"
    url += f"&per_page={limit}"
    body = (fetch or _fetch)(url)
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError) as exc:
        raise SkillpackError("GitHub returned an unreadable search response") from exc
    results = []
    for item in payload.get("items", []):
        stars = int(item.get("stargazers_count") or 0)
        if stars < min_stars:
            continue
        license_info = item.get("license") or {}
        spdx = license_info.get("spdx_id") or ""
        results.append(
            RepoResult(
                full_name=item.get("full_name", ""),
                description=(item.get("description") or "").strip(),
                stars=stars,
                url=item.get("html_url", ""),
                default_branch=item.get("default_branch") or "main",
                updated_at=item.get("updated_at") or "",
                pushed_at=item.get("pushed_at") or "",
                topics=tuple(
                    topic for topic in (item.get("topics") or [])
                    if isinstance(topic, str) and topic
                ),
                language=item.get("language") or "",
                license=spdx if spdx and spdx != "NOASSERTION"
                else (license_info.get("name") or ""),
            )
        )
    return results


def _extract_tarball(data: bytes, dest: Path) -> Path:
    """Extract a GitHub tarball into *dest*; return the repo root folder.

    GitHub archives wrap everything in one top-level ``repo-ref/`` folder.
    Members that would escape *dest* (absolute paths, ``..``) and non-file
    members (links, devices) are refused outright — a skill pack has no
    business containing them.
    """
    try:
        archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    except tarfile.TarError as exc:
        raise SkillpackError("downloaded archive is not a valid tar.gz") from exc
    with archive:
        members = archive.getmembers()
        roots = set()
        for member in members:
            name = member.name
            parts = Path(name).parts
            if Path(name).is_absolute() or ".." in parts:
                raise SkillpackError(f"refusing unsafe path in archive: {name}")
            if not (member.isfile() or member.isdir()):
                raise SkillpackError(f"refusing non-file entry in archive: {name}")
            if parts:
                roots.add(parts[0])
        if len(roots) != 1:
            raise SkillpackError("unexpected archive layout (no single repo root)")
        # Python 3.12+ has a data filter; older versions rely on the checks
        # above, which already reject traversal and special files.
        try:
            archive.extractall(dest, filter="data")
        except TypeError:
            archive.extractall(dest)
    return dest / roots.pop()


def _skill_name(skill_dir: Path) -> str:
    """Read the declared skill name from a folder's SKILL.md frontmatter."""
    skill_file = skill_dir / SKILL_FILENAME
    if not skill_file.is_file():
        raise SkillpackError(f"no {SKILL_FILENAME} in {skill_dir.name}/ — not a skill folder")
    try:
        fields, _ = parse_frontmatter(
            skill_file.read_text(encoding="utf-8", errors="replace")
        )
    except FrontmatterError as exc:
        raise SkillpackError(f"invalid {SKILL_FILENAME} frontmatter: {exc}") from exc
    name = text_field(fields, "name").strip()
    if not name or "/" in name or name in (".", ".."):
        raise SkillpackError(f"{SKILL_FILENAME} does not declare a usable skill name")
    return name


def _locate_skill(repo_root: Path, source: GitHubSource) -> Path:
    """Find the skill folder inside an extracted repo."""
    if source.path:
        folder = repo_root / source.path
        if not folder.is_dir():
            raise SkillpackError(
                f"{source.owner}/{source.repo} has no folder {source.path!r} "
                f"(ref: {source.ref or 'default branch'})"
            )
        return folder
    if (repo_root / SKILL_FILENAME).is_file():
        return repo_root
    # A library repo: skills live under skills/<name>/ or directly in
    # top-level folders. Install only when the choice is unambiguous.
    candidates = sorted(
        folder
        for pattern in ("skills/*", "*")
        for folder in repo_root.glob(pattern)
        if folder.is_dir() and (folder / SKILL_FILENAME).is_file()
    )
    # De-duplicate while keeping order (a top-level "skills" folder with a
    # SKILL.md of its own would otherwise be counted twice via both globs
    # only if it also matches skills/*, which it cannot).
    seen: set[Path] = set()
    unique = [c for c in candidates if not (c in seen or seen.add(c))]
    if len(unique) == 1:
        return unique[0]
    if not unique:
        raise SkillpackError(
            f"no skill found in {source.owner}/{source.repo} — expected a "
            f"{SKILL_FILENAME} at the repo root or under skills/<name>/"
        )
    choices = ", ".join(
        f"{SPEC_PREFIX}{source.owner}/{source.repo}/"
        f"{folder.relative_to(repo_root).as_posix()}"
        for folder in unique
    )
    raise SkillpackError(
        f"{source.owner}/{source.repo} contains {len(unique)} skills — "
        f"pick one: {choices}"
    )


def install_from_github(
    spec: str | GitHubSource,
    target_dir: str | Path = DEFAULT_SKILLS_DIR,
    force: bool = False,
    fetch: Fetcher | None = None,
) -> Path:
    """Download a skill from GitHub and install it into *target_dir*.

    The skill is validated exactly like a local install, and an existing
    skill is only overwritten with *force*. Returns the installed folder.
    """
    source = parse_github_source(spec) if isinstance(spec, str) else spec
    data = (fetch or _fetch)(source.tarball_url)
    with tempfile.TemporaryDirectory(prefix="skillpack-github-") as tmp:
        tmp_path = Path(tmp)
        repo_root = _extract_tarball(data, tmp_path / "repo")
        skill_dir = _locate_skill(repo_root, source)
        # Validation requires folder name == skill name, but the extracted
        # folder is named after the repo/ref. Stage it under its declared
        # name, then let the normal install path validate and copy it.
        staged = tmp_path / "stage" / _skill_name(skill_dir)
        staged.parent.mkdir(parents=True)
        shutil.copytree(skill_dir, staged)
        return install_skill(staged, target_dir, force=force)
