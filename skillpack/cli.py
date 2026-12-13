"""Command-line interface for skillpack."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .core import DEFAULT_SKILLS_DIR, SkillpackError, init_skill, install_skill, list_skills
from .github import find_skills, install_from_github, is_github_spec
from .pack import ARCHIVE_SUFFIX, pack_skill, unpack_skill
from .validate import validate_skill


def _cmd_init(args: argparse.Namespace) -> int:
    folder = init_skill(args.path, name=args.name)
    print(f"created skill scaffold: {folder}")
    print(f"edit {folder / 'SKILL.md'}, then run: skillpack validate {folder}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    result = validate_skill(args.path)
    for warning in result.warnings:
        print(f"WARN  {warning}")
    if result.ok:
        print(f"PASS  {result.name} — {result.description}")
        return 0
    for error in result.errors:
        print(f"FAIL  {error}")
    return 1


def _cmd_list(args: argparse.Namespace) -> int:
    skills = list_skills(args.directory)
    if not skills:
        print(f"no skills found in {args.directory}")
        return 0
    for skill in skills:
        if skill.result.ok:
            print(f"{skill.name} — {skill.description}")
        else:
            problems = "; ".join(skill.result.errors)
            print(f"{skill.path.name} — INVALID: {problems}")
    return 0


def _cmd_find(args: argparse.Namespace) -> int:
    keyword = " ".join(args.keyword)
    results = find_skills(keyword, limit=args.limit)
    if not results:
        print(f"no skill packs found on GitHub for {keyword!r}")
        return 0
    for repo in results:
        print(f"{repo.full_name}  ★{repo.stars}")
        if repo.description:
            print(f"  {repo.description}")
        print(f"  {repo.install_hint}")
    return 0


def _cmd_install(args: argparse.Namespace) -> int:
    if is_github_spec(args.source):
        dest = install_from_github(args.source, args.target, force=args.force)
        print(f"installed: {dest}")
        return 0
    source = Path(args.source)
    if source.is_file() and source.name.endswith(ARCHIVE_SUFFIX):
        dest = unpack_skill(source, args.target, force=args.force)
    else:
        dest = install_skill(source, args.target, force=args.force)
    print(f"installed: {dest}")
    return 0


def _cmd_pack(args: argparse.Namespace) -> int:
    archive = pack_skill(args.path, output=args.output)
    print(f"packed: {archive}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="skillpack",
        description="Scaffold, validate, list, find, install, and pack reusable "
        "skills for AI assistants.",
    )
    parser.add_argument("--version", action="version", version=f"skillpack {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="scaffold a new skill folder")
    p_init.add_argument("path", help="folder to create, e.g. skills/my-skill")
    p_init.add_argument("--name", help="skill name (default: folder name)")
    p_init.set_defaults(func=_cmd_init)

    p_validate = sub.add_parser("validate", help="validate a skill folder")
    p_validate.add_argument("path", help="skill folder to check")
    p_validate.set_defaults(func=_cmd_validate)

    p_list = sub.add_parser("list", help="list skills in a directory")
    p_list.add_argument("directory", help="directory containing skill folders")
    p_list.set_defaults(func=_cmd_list)

    p_find = sub.add_parser("find", help="search GitHub for skill packs")
    p_find.add_argument("keyword", nargs="+", help="words to search for")
    p_find.add_argument(
        "--limit", type=int, default=10, help="maximum results (default: 10)"
    )
    p_find.set_defaults(func=_cmd_find)

    p_install = sub.add_parser(
        "install",
        help="install a skill folder, .skillpack.zip archive, or github:owner/repo[/path]",
    )
    p_install.add_argument(
        "source",
        help="skill folder, .skillpack.zip archive, or github:owner/repo[/path][@ref]",
    )
    p_install.add_argument(
        "--target",
        default=str(DEFAULT_SKILLS_DIR),
        help=f"skills directory to install into (default: {DEFAULT_SKILLS_DIR})",
    )
    p_install.add_argument(
        "--force", action="store_true", help="overwrite an existing skill"
    )
    p_install.set_defaults(func=_cmd_install)

    p_pack = sub.add_parser("pack", help="zip a skill folder into an archive")
    p_pack.add_argument("path", help="skill folder to pack")
    p_pack.add_argument(
        "-o", "--output", help="archive path (default: <name>.skillpack.zip)"
    )
    p_pack.set_defaults(func=_cmd_pack)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SkillpackError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
