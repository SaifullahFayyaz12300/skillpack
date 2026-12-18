"""Tests for the GitHub finder/installer — HTTP is mocked throughout."""

import io
import json
import tarfile
import urllib.parse

import pytest

from skillpack.cli import main
from skillpack.core import SkillpackError
from skillpack.github import (
    find_skills,
    install_from_github,
    is_github_spec,
    parse_github_source,
)

SKILL_MD = """---
name: {name}
description: A useful demo skill for testing purposes.
---

# Demo

Do the thing.
"""


def make_tarball(files, root="repo-main"):
    """Build an in-memory GitHub-style tar.gz: {relative path: text}."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for relpath, text in files.items():
            data = text.encode("utf-8")
            info = tarfile.TarInfo(f"{root}/{relpath}")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def fetch_returning(body, seen=None):
    def _fetch(url):
        if seen is not None:
            seen.append(url)
        return body

    return _fetch


# --- spec parsing -------------------------------------------------------


def test_parse_plain_repo():
    source = parse_github_source("github:alice/skill-pack")
    assert (source.owner, source.repo, source.path, source.ref) == (
        "alice",
        "skill-pack",
        "",
        None,
    )
    assert source.tarball_url.endswith("/repos/alice/skill-pack/tarball")


def test_parse_path_and_ref():
    source = parse_github_source("github:alice/pack/skills/demo@v1.2.0")
    assert source.path == "skills/demo"
    assert source.ref == "v1.2.0"
    assert source.spec == "github:alice/pack/skills/demo@v1.2.0"
    assert source.tarball_url == (
        "https://codeload.github.com/alice/pack/tar.gz/v1.2.0"
    )


@pytest.mark.parametrize(
    "spec",
    ["alice/pack", "github:alice", "github:", "github:alice/pack/../etc",
     "github:alice/pack@", "github:al ice/pack"],
)
def test_parse_rejects_bad_specs(spec):
    with pytest.raises(SkillpackError):
        parse_github_source(spec)


def test_is_github_spec():
    assert is_github_spec("github:alice/pack")
    assert not is_github_spec("skills/demo")


# --- find ---------------------------------------------------------------


def test_find_skills_parses_search_results():
    payload = {
        "items": [
            {
                "full_name": "alice/caption-skills",
                "description": "Caption skills for short video",
                "stargazers_count": 42,
                "html_url": "https://github.com/alice/caption-skills",
                "default_branch": "main",
            },
            {"full_name": "bob/empty", "description": None},
        ]
    }
    seen = []
    results = find_skills(
        "video captions", fetch=fetch_returning(json.dumps(payload).encode(), seen)
    )
    assert [r.full_name for r in results] == ["alice/caption-skills", "bob/empty"]
    assert results[0].stars == 42
    assert results[0].install_hint == "skillpack install github:alice/caption-skills"
    assert results[1].description == ""
    query = urllib.parse.unquote(seen[0])
    assert "video captions skill in:name,description,topics" in query
    assert "sort=stars" in seen[0]


def test_find_skills_rejects_empty_keyword():
    with pytest.raises(SkillpackError):
        find_skills("  ", fetch=fetch_returning(b"{}"))


def _search_payload():
    return {
        "items": [
            {
                "full_name": "alice/caption-skills",
                "description": "Caption skills for short video",
                "stargazers_count": 42,
                "html_url": "https://github.com/alice/caption-skills",
                "default_branch": "main",
                "updated_at": "2026-12-10T09:30:00Z",
                "pushed_at": "2026-12-09T08:00:00Z",
                "topics": ["video", "captions"],
                "language": "Python",
                "license": {"spdx_id": "MIT", "name": "MIT License"},
            },
            {
                "full_name": "bob/tiny",
                "description": "Small pack",
                "stargazers_count": 3,
                "html_url": "https://github.com/bob/tiny",
                "default_branch": "main",
            },
        ]
    }


@pytest.mark.parametrize(
    "sort,expected",
    [
        ("stars", ["sort=stars", "order=desc"]),
        ("updated", ["sort=updated", "order=desc"]),
        ("best-match", []),
    ],
)
def test_find_skills_sort_param(sort, expected):
    seen = []
    find_skills(
        "captions", sort=sort,
        fetch=fetch_returning(json.dumps(_search_payload()).encode(), seen),
    )
    for fragment in expected:
        assert fragment in seen[0]
    if sort == "best-match":
        # GitHub relevance is the absence of a sort parameter.
        assert "sort=" not in seen[0]
        assert "order=" not in seen[0]


def test_find_skills_rejects_unknown_sort():
    with pytest.raises(SkillpackError, match="invalid sort"):
        find_skills("captions", sort="newest", fetch=fetch_returning(b"{}"))


def test_find_skills_min_stars_filters_and_qualifies():
    seen = []
    results = find_skills(
        "captions", min_stars=10,
        fetch=fetch_returning(json.dumps(_search_payload()).encode(), seen),
    )
    # Server-side qualifier spends the limit on qualifying repos...
    assert "stars:>=10" in urllib.parse.unquote(seen[0])
    # ...and the client-side filter drops anything below the floor.
    assert [r.full_name for r in results] == ["alice/caption-skills"]


def test_find_skills_extra_fields_and_to_dict():
    results = find_skills(
        "captions",
        fetch=fetch_returning(json.dumps(_search_payload()).encode()),
    )
    top, bare = results
    assert top.updated_at == "2026-12-10T09:30:00Z"
    assert top.pushed_at == "2026-12-09T08:00:00Z"
    assert top.topics == ("video", "captions")
    assert top.language == "Python"
    assert top.license == "MIT"
    # Payloads missing the extra fields default to empty.
    assert (bare.updated_at, bare.pushed_at, bare.topics,
            bare.language, bare.license) == ("", "", (), "", "")
    row = top.to_dict()
    assert row["full_name"] == "alice/caption-skills"
    assert row["topics"] == ["video", "captions"]
    assert row["license"] == "MIT"
    assert row["install_hint"] == (
        "skillpack install github:alice/caption-skills"
    )
    json.dumps(row)  # must be JSON-serializable as-is


@pytest.mark.parametrize(
    "kwargs",
    [{"limit": 0}, {"limit": -2}, {"min_stars": -1}],
)
def test_find_skills_rejects_invalid_limit_and_min_stars(kwargs):
    with pytest.raises(SkillpackError, match="must be at least"):
        find_skills("captions", fetch=fetch_returning(b"{}"), **kwargs)


# --- install ------------------------------------------------------------


def test_install_skill_at_repo_root(tmp_path):
    tarball = make_tarball({"SKILL.md": SKILL_MD.format(name="demo")})
    seen = []
    dest = install_from_github(
        "github:alice/demo", tmp_path / "skills", fetch=fetch_returning(tarball, seen)
    )
    assert dest == tmp_path / "skills" / "demo"
    assert (dest / "SKILL.md").is_file()
    assert seen[0].endswith("/repos/alice/demo/tarball")


def test_install_skill_from_subfolder_with_extras(tmp_path):
    tarball = make_tarball(
        {
            "README.md": "# pack\n",
            "skills/credit-saver/SKILL.md": SKILL_MD.format(name="credit-saver"),
            "skills/credit-saver/log-template.md": "# log\n",
            "skills/other/SKILL.md": SKILL_MD.format(name="other"),
        }
    )
    dest = install_from_github(
        "github:alice/pack/skills/credit-saver",
        tmp_path / "skills",
        fetch=fetch_returning(tarball),
    )
    assert (dest / "log-template.md").is_file()


def test_install_single_skill_library_without_path(tmp_path):
    tarball = make_tarball(
        {"skills/only-one/SKILL.md": SKILL_MD.format(name="only-one")}
    )
    dest = install_from_github(
        "github:alice/pack", tmp_path / "skills", fetch=fetch_returning(tarball)
    )
    assert dest.name == "only-one"


def test_install_ambiguous_library_lists_choices(tmp_path):
    tarball = make_tarball(
        {
            "skills/one/SKILL.md": SKILL_MD.format(name="one"),
            "skills/two/SKILL.md": SKILL_MD.format(name="two"),
        }
    )
    with pytest.raises(SkillpackError, match="contains 2 skills"):
        install_from_github(
            "github:alice/pack", tmp_path / "skills", fetch=fetch_returning(tarball)
        )


def test_install_missing_path_and_no_skill(tmp_path):
    tarball = make_tarball({"README.md": "# nothing here\n"})
    with pytest.raises(SkillpackError, match="no skill found"):
        install_from_github(
            "github:alice/pack", tmp_path / "skills", fetch=fetch_returning(tarball)
        )
    with pytest.raises(SkillpackError, match="no folder"):
        install_from_github(
            "github:alice/pack/skills/demo",
            tmp_path / "skills",
            fetch=fetch_returning(tarball),
        )


def test_install_refuses_invalid_skill(tmp_path):
    tarball = make_tarball(
        {"SKILL.md": "---\nname: demo\ndescription: short\n---\n\n# Demo\n"}
    )
    with pytest.raises(SkillpackError, match="invalid skill"):
        install_from_github(
            "github:alice/demo", tmp_path / "skills", fetch=fetch_returning(tarball)
        )
    assert not (tmp_path / "skills" / "demo").exists()


def test_install_refuses_path_traversal(tmp_path):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        data = b"evil"
        info = tarfile.TarInfo("repo-main/../../evil.txt")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    with pytest.raises(SkillpackError, match="unsafe path"):
        install_from_github(
            "github:alice/pack",
            tmp_path / "skills",
            fetch=fetch_returning(buffer.getvalue()),
        )
    assert not (tmp_path / "evil.txt").exists()


def test_install_existing_needs_force(tmp_path):
    tarball = make_tarball({"SKILL.md": SKILL_MD.format(name="demo")})
    fetch = fetch_returning(tarball)
    install_from_github("github:alice/demo", tmp_path / "skills", fetch=fetch)
    with pytest.raises(SkillpackError, match="already exists"):
        install_from_github("github:alice/demo", tmp_path / "skills", fetch=fetch)
    dest = install_from_github(
        "github:alice/demo", tmp_path / "skills", force=True, fetch=fetch
    )
    assert (dest / "SKILL.md").is_file()


# --- CLI ----------------------------------------------------------------


def test_cli_find(tmp_path, capsys, monkeypatch):
    payload = {
        "items": [
            {
                "full_name": "alice/caption-skills",
                "description": "Caption skills",
                "stargazers_count": 7,
                "html_url": "https://github.com/alice/caption-skills",
                "default_branch": "main",
            }
        ]
    }
    monkeypatch.setattr(
        "skillpack.github._fetch", fetch_returning(json.dumps(payload).encode())
    )
    assert main(["find", "captions"]) == 0
    out = capsys.readouterr().out
    assert "alice/caption-skills" in out
    assert "skillpack install github:alice/caption-skills" in out


def test_cli_find_json_shape(capsys, monkeypatch):
    seen = []
    monkeypatch.setattr(
        "skillpack.github._fetch",
        fetch_returning(json.dumps(_search_payload()).encode(), seen),
    )
    assert main(["find", "video", "captions", "--sort", "updated",
                 "--min-stars", "10", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["keyword"] == "video captions"
    assert report["count"] == 1
    (row,) = report["results"]
    assert row["full_name"] == "alice/caption-skills"
    assert row["stars"] == 42
    assert row["topics"] == ["video", "captions"]
    assert row["install_hint"] == (
        "skillpack install github:alice/caption-skills"
    )
    assert "sort=updated" in seen[0]


def test_cli_find_json_empty_results(capsys, monkeypatch):
    monkeypatch.setattr(
        "skillpack.github._fetch", fetch_returning(b'{"items": []}')
    )
    assert main(["find", "nothing-matches-this", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report == {
        "keyword": "nothing-matches-this", "count": 0, "results": [],
    }


def test_cli_find_human_shows_updated_and_topics(capsys, monkeypatch):
    monkeypatch.setattr(
        "skillpack.github._fetch",
        fetch_returning(json.dumps(_search_payload()).encode()),
    )
    assert main(["find", "captions"]) == 0
    out = capsys.readouterr().out
    assert "updated 2026-12-09" in out
    assert "topics: video, captions" in out


@pytest.mark.parametrize(
    "argv",
    [["find", "captions", "--limit", "0"],
     ["find", "captions", "--min-stars", "-1"]],
)
def test_cli_find_rejects_invalid_numbers(argv, capsys, monkeypatch):
    # Validation happens before any request is made.
    def _boom(url):
        raise AssertionError("fetch must not be called")

    monkeypatch.setattr("skillpack.github._fetch", _boom)
    assert main(argv) == 1
    assert "must be at least" in capsys.readouterr().err


def test_cli_install_github(tmp_path, capsys, monkeypatch):
    tarball = make_tarball({"SKILL.md": SKILL_MD.format(name="demo")})
    monkeypatch.setattr("skillpack.github._fetch", fetch_returning(tarball))
    target = tmp_path / "skills"
    assert (
        main(["install", "github:alice/demo", "--target", str(target)]) == 0
    )
    assert (target / "demo" / "SKILL.md").is_file()
    assert "installed:" in capsys.readouterr().out
