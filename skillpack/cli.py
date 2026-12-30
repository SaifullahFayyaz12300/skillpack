"""Command-line interface for skillpack."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .anchors import build_anchors, render_anchors, write_anchors
from .audit import audit
from .autolinks import (build_autolinks, render_autolinks,
                        write_autolinks)
from .blockquotes import (build_blockquotes, render_blockquotes,
                          write_blockquotes)
from .bump import BUMP_PARTS, bump_skills
from .bundle import export_bundle, import_bundle
from .catalog import build_catalog
from .changelog import build_changelog
from .codeblocks import build_codeblocks, render_codeblocks, write_codeblocks
from .completion import SUPPORTED_SHELLS, generate_completion
from .config import default_skills_dir, load_config, set_skills_dir
from .core import SkillpackError, init_skill, list_skills, remove_skill
from .coverage import library_coverage
from .diff import diff_skills
from .doctor import doctor
from .duplicates import DEFAULT_THRESHOLD, find_duplicates
from .dupfiles import find_duplicate_files, render_dupfiles
from .emphasis import build_emphasis, render_emphasis, write_emphasis
from .entities import build_entities, render_entities, write_entities
from .fmt import format_skills
from .footnotes import build_footnotes, render_footnotes, write_footnotes
from .freeze import freeze_library, restore_freeze, write_freeze
from .frontmatter_cmd import (edit_frontmatter, parse_frontmatter_value,
                              read_frontmatter, render_frontmatter)
from .github import FIND_SORTS, find_skills
from .headings import build_headings, render_headings, write_headings
from .images import build_images, render_images, write_images
from .inlinecode import (build_inline_code, render_inline_code,
                         write_inline_code)
from .graph import skill_graph
from .index import build_skill_index
from .lint import lint_skills
from .links import build_links, render_links, write_links
from .lists import build_lists, render_lists, write_lists
from .lockfile import forget_install, read_lock
from .highlights import (build_highlights, render_highlights,
                         write_highlights)
from .superscripts import (build_superscripts, render_superscripts,
                           write_superscripts)
from .subscripts import (build_subscripts, render_subscripts,
                         write_subscripts)
from .kbd import build_kbd, render_kbd, write_kbd
from .math import build_math, render_math, write_math
from .outline import DEFAULT_OUTLINE_MAX_DEPTH, build_outline, render_outline
from .outdated import check_outdated
from .pack import archive_sha256, inspect_archive, pack_skill
from .pin import list_pins, pin_skills, unpin_skills
from .preview import PreviewResult, preview_install
from .prompt import DEFAULT_PROMPT_MAX_FILE_BYTES, build_prompt
from .prune import prune_library
from .readme import build_readme, write_readme
from .registry import build_index, registry_path, search, write_index
from .related import DEFAULT_LIMIT, related_skills
from .rename import rename_skill
from .show import show_skill
from .stats import library_stats
from .strikethrough import (build_strikethrough,
                            render_strikethrough,
                            write_strikethrough)
from .tables import build_tables, render_tables, write_tables
from .tags import library_tags
from .toc import DEFAULT_TOC_MAX_DEPTH, generate_toc
from .todos import build_todos, render_todos, write_todos
from .tree import build_tree, render_tree
from .update import install_from_source, update_skills
from .validate import validate_skill
from .verify import is_bare_name, verify_library, verify_paths


def _cmd_init(args: argparse.Namespace) -> int:
    folder = init_skill(args.path, name=args.name, from_skill=args.from_skill)
    print(f"created skill scaffold: {folder}")
    if args.from_skill:
        print(f"copied from {args.from_skill} — update the description and "
              "body in SKILL.md so they describe the new skill, not the old one")
    print(f"edit {folder / 'SKILL.md'}, then run: skillpack validate {folder}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    """Validate one or more skill folders.

    --strict promotes warnings (unknown frontmatter fields, TODO or
    over-long descriptions, non-portable names) to failures, so CI can
    hold a library to the full standard. --json emits one object per
    path for tooling. Exit code is 0 only when every path passes.
    """
    rows = []
    all_ok = True
    for path in args.paths:
        result = validate_skill(path)
        passed = result.ok and not (args.strict and result.warnings)
        all_ok = all_ok and passed
        rows.append({
            "path": str(path), "name": result.name, "ok": passed,
            "strict": bool(args.strict), "description": result.description,
            "version": result.version, "author": result.author,
            "tags": list(result.tags),
            "errors": result.errors, "warnings": result.warnings,
        })
        if not args.json:
            for warning in result.warnings:
                label = "FAIL" if args.strict else "WARN"
                print(f"{label}  {path}: {warning}")
            if passed:
                print(f"PASS  {result.name} — {result.description}")
            for error in result.errors:
                print(f"FAIL  {path}: {error}")
    if args.json:
        print(json.dumps(rows, indent=2))
    elif len(rows) > 1:
        print(f"{sum(r['ok'] for r in rows)}/{len(rows)} skills valid"
              + (" (strict)" if args.strict else ""))
    return 0 if all_ok else 1


def _cmd_list(args: argparse.Namespace) -> int:
    """List skills in a directory, with recorded source/pin state.

    A pinned skill (`skillpack pin`) is marked `[pinned vX]` in
    text output (`[pinned vX, installed vY]` when the installed
    version drifted off the pin) and carries `pinned` /
    `pinned_version` in `--json`, alongside the recorded `source`.
    Unrecorded folders report `pinned: false`.
    """
    args.directory = args.directory or str(default_skills_dir())
    skills = list_skills(args.directory)
    lock = read_lock(args.directory)

    def entry_for(skill):
        return lock.get(skill.name) or lock.get(skill.path.name)

    if args.json:
        rows = []
        for skill in skills:
            entry = entry_for(skill)
            rows.append({
                "name": skill.name,
                "path": str(skill.path),
                "ok": skill.result.ok,
                "description": skill.description,
                "version": skill.result.version,
                "author": skill.result.author,
                "tags": skill.tags,
                "source": entry.source if entry else None,
                "pinned": bool(entry and entry.pinned),
                "pinned_version": (entry.effective_pinned_version
                                   if entry else None),
                "errors": skill.result.errors,
                "warnings": skill.result.warnings,
            })
        print(json.dumps(rows, indent=2))
        return 0
    if not skills:
        print(f"no skills found in {args.directory}")
        return 0
    for skill in skills:
        entry = entry_for(skill)
        marker = ""
        if entry is not None and entry.pinned:
            held = entry.effective_pinned_version
            marker = f" [pinned v{held}]" if held else " [pinned]"
            if entry.pin_drifted:
                marker = (f" [pinned v{held}, "
                          f"installed v{entry.version}]")
        if skill.result.ok:
            line = f"{skill.name} — {skill.description}"
            if skill.tags:
                line += f" (tags: {', '.join(skill.tags)})"
            print(line + marker)
        else:
            problems = "; ".join(skill.result.errors)
            print(f"{skill.path.name} — INVALID: {problems}{marker}")
    return 0


def _cmd_find(args: argparse.Namespace) -> int:
    """Search GitHub for skill packs.

    --sort picks stars (default), updated, or best-match (GitHub
    relevance); --min-stars drops repositories below a star floor;
    --json emits {keyword, count, results} for tooling, with an
    empty result set still valid JSON (count 0). Invalid --limit /
    --min-stars values fail with a clear error before any request.
    """
    keyword = " ".join(args.keyword)
    results = find_skills(keyword, limit=args.limit, sort=args.sort,
                          min_stars=args.min_stars)
    if args.json:
        print(json.dumps({
            "keyword": keyword,
            "count": len(results),
            "results": [repo.to_dict() for repo in results],
        }, indent=2))
        return 0
    if not results:
        print(f"no skill packs found on GitHub for {keyword!r}")
        return 0
    for repo in results:
        print(f"{repo.full_name}  ★{repo.stars}")
        if repo.description:
            print(f"  {repo.description}")
        details = []
        updated = (repo.pushed_at or repo.updated_at)[:10]
        if updated:
            details.append(f"updated {updated}")
        if repo.topics:
            details.append("topics: " + ", ".join(repo.topics))
        if repo.language:
            details.append(repo.language)
        if repo.license:
            details.append(repo.license)
        if details:
            print("  " + " · ".join(details))
        print(f"  {repo.install_hint}")
    return 0


def _install_from_source(source: str, target: str, force: bool) -> Path:
    """Install from any supported source and record it in the lockfile.

    The shared implementation lives in :mod:`skillpack.update` so
    ``install`` and ``update`` can never drift apart.
    """
    return install_from_source(source, target, force=force)


def _print_preview(preview: PreviewResult, show_files: bool) -> None:
    label = preview.name + (f" v{preview.version}" if preview.version else "")
    if preview.author:
        label += f" by {preview.author}"
    print(label)
    if preview.description:
        print(f"  {preview.description}")
    print(f"  source: {preview.source} ({preview.source_kind})")
    print(f"  destination: {preview.destination}")
    if preview.errors:
        print("  validation: INVALID")
    elif preview.warnings:
        print(f"  validation: valid ({len(preview.warnings)} warning(s))")
    else:
        print("  validation: valid")
    for error in preview.errors:
        print(f"  error: {error}")
    for warning in preview.warnings:
        print(f"  warning: {warning}")
    print(f"  files: {len(preview.files)} file(s), "
          f"{preview.total_size} bytes "
          f"({_human_bytes(preview.total_size)}) total")
    if show_files:
        for name, size in preview.files:
            print(f"    {name}  ({size} bytes)")
    if preview.status == "ready":
        print(f"  verdict: ready — run: skillpack install {preview.source}")
    elif preview.status == "blocked-exists":
        print("  verdict: blocked — destination already exists; "
              "install would need --force to overwrite")
    elif preview.status == "blocked-same-folder":
        print("  verdict: blocked — source is already the destination folder")
    else:
        print("  verdict: blocked — install would refuse this invalid skill")


def _cmd_preview(args: argparse.Namespace) -> int:
    """Preview an install (folder, archive, or github:) read-only.

    Shows the skill's identity, validation exactly as install would
    judge it, the files and total size that would arrive, the
    destination, and whether that spot is free. Exit 0 only when a
    plain install would succeed; 1 when it would be blocked
    (invalid skill, destination taken, or source already in place).
    Nothing is written and no lockfile entry is recorded.
    """
    target = args.target or str(default_skills_dir())
    preview = preview_install(args.source, target)
    if args.json:
        print(json.dumps(preview.to_dict(), indent=2))
    else:
        _print_preview(preview, show_files=args.files)
    return 0 if preview.ready else 1


def _cmd_install(args: argparse.Namespace) -> int:
    """Install one or more sources (folder, archive, or github:).

    Batch installs attempt every source in order — one failure does
    not stop the rest — then print a summary; exit 0 only when every
    source installed (or, with --dry-run, every preview is ready).
    --json reports each source: a single source keeps the plain
    object shape, several sources wrap as {count, installed/ready,
    results}. A repeated skill in one batch fails on its second
    occurrence unless --force, exactly as installing it twice would.
    """
    args.target = args.target or str(default_skills_dir())
    sources = args.sources
    if args.dry_run:
        rows = []
        all_ready = True
        for source in sources:
            try:
                preview = preview_install(source, args.target)
            except SkillpackError as exc:
                all_ready = False
                rows.append({"source": source, "ready": False,
                             "status": "error", "error": str(exc)})
                if not args.json:
                    print(f"error: {source}: {exc}", file=sys.stderr)
                continue
            all_ready = all_ready and preview.ready
            rows.append(preview.to_dict())
            if not args.json:
                _print_preview(preview, show_files=False)
        if args.json:
            payload = rows[0] if len(rows) == 1 else {
                "count": len(rows),
                "ready": sum(1 for r in rows if r.get("ready")),
                "results": rows,
            }
            print(json.dumps(payload, indent=2))
        else:
            print("dry run: nothing installed")
            if len(sources) > 1:
                ready = sum(1 for r in rows if r.get("ready"))
                print(f"{ready}/{len(sources)} ready to install")
        return 0 if all_ready else 1
    rows = []
    failures = 0
    for source in sources:
        try:
            dest = _install_from_source(source, args.target,
                                        force=args.force)
        except SkillpackError as exc:
            failures += 1
            rows.append({"source": source, "ok": False,
                         "error": str(exc)})
            if not args.json:
                print(f"error: {source}: {exc}", file=sys.stderr)
            continue
        result = validate_skill(dest)
        lock = read_lock(args.target)
        entry = lock.get(dest.name)
        rows.append({
            "source": source, "ok": True, "name": dest.name,
            "destination": str(dest), "version": result.version,
            "recorded_source": entry.source if entry else None,
        })
        if not args.json:
            print(f"installed: {dest}")
    if args.json:
        payload = rows[0] if len(rows) == 1 else {
            "count": len(rows),
            "installed": sum(1 for r in rows if r["ok"]),
            "results": rows,
        }
        print(json.dumps(payload, indent=2))
    elif len(sources) > 1:
        print(f"{len(sources) - failures}/{len(sources)} installed")
    return 0 if failures == 0 else 1


def _cmd_update(args: argparse.Namespace) -> int:
    """Update skills from their recorded lockfile sources.

    Several names update in one batch — every requested skill is
    attempted, one failure does not stop the rest — and no names
    means every recorded skill, with unrecorded installed folders
    reported as skipped (no source to update from). A skill whose
    recorded local source declares the installed version (or an
    older one) is up-to-date and not re-installed, unless --force.
    A pinned skill (`skillpack pin`) is skipped whatever its source
    holds, unless --force (which updates it and keeps the pin).
    --dry-run writes nothing: versions are compared as `outdated`
    compares them (recorded local source, plus the registry index),
    and GitHub sources report would-check rather than being
    fetched. --json emits {target, dry_run, force, count, summary,
    results}. Exit code is 1 when any skill failed.
    """
    target = args.target or str(default_skills_dir())
    report = update_skills(args.names or None, target,
                           dry_run=args.dry_run, force=args.force,
                           index=args.index)
    if not args.names and not report.results:
        message = (f"no installs recorded in {target} — install a skill "
                   "first; installs are recorded in the lockfile from "
                   "then on")
        if args.json:
            print(json.dumps({**report.to_dict(), "error": message},
                             indent=2))
        else:
            print(f"error: {message}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 1 if report.failed else 0
    for result in report.results:
        version = f" v{result.version}" if result.version else ""
        source = f" (from {result.source})" if result.source else ""
        if result.status == "failed":
            print(f"FAIL  {result.name}: {result.error}", file=sys.stderr)
        elif result.status == "updated":
            change = (f" {result.detail}" if result.detail else version)
            print(f"updated: {result.name}{change}{source}")
        elif result.status == "up-to-date":
            print(f"up-to-date: {result.name}{version}{source} "
                  f"— {result.detail}")
        elif result.status == "would-update":
            change = version
            if (result.previous_version and result.version
                    and result.previous_version != result.version):
                change = (f" v{result.previous_version} -> "
                          f"v{result.version}")
            print(f"would update: {result.name}{change}{source} "
                  f"— {result.detail}")
        elif result.status == "pinned":
            print(f"pinned: {result.name}{version}{source} "
                  f"— {result.detail}")
        elif result.status == "would-check":
            print(f"would check: {result.name}{version}{source} "
                  f"— {result.detail}")
        else:  # skipped-no-source
            print(f"skipped: {result.name}{version} — {result.detail}")
    if args.dry_run:
        print("dry run: nothing updated")
    summary = report.summary
    print(f"summary: {summary['updated']} updated, "
          f"{summary['up-to-date']} up-to-date, "
          f"{summary['would-update']} would update, "
          f"{summary['would-check']} would check, "
          f"{summary['pinned']} pinned, "
          f"{summary['skipped-no-source']} skipped (no source), "
          f"{summary['failed']} failed")
    return 1 if report.failed else 0


def _cmd_outdated(args: argparse.Namespace) -> int:
    """Report newer versions available, updating nothing.

    Exit code is 1 when any *unpinned* skill is outdated (so
    CI/startup checks can gate on it) and 0 otherwise — a pinned
    outdated skill is a deliberate hold (marked [pinned]), and
    missing/unknown entries are reported but do not fail the check.
    """
    directory = args.directory or str(default_skills_dir())
    report = check_outdated(directory, index=args.index)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 1 if report.any_outdated else 0
    if not report.entries:
        print(f"no skills found in {directory}")
        return 0
    for entry in report.entries:
        installed = (f" v{entry.installed_version}"
                     if entry.installed_version else "")
        detail = f" — {entry.detail}" if entry.detail else ""
        marker = " [pinned]" if entry.pinned else ""
        if entry.status == "outdated":
            hint = (f"; run: skillpack update {entry.name}"
                    if entry.source and not entry.pinned else "")
            print(f"{'OUTDATED':<8}  {entry.name}{marker} "
                  f"{entry.installed_version} -> {entry.available_version} "
                  f"(from {entry.checked_via}{hint}){detail}")
        elif entry.status == "up-to-date":
            print(f"{'OK':<8}  {entry.name}{marker}{installed}{detail}")
        elif entry.status == "ahead":
            print(f"{'AHEAD':<8}  {entry.name}{marker}{installed} "
                  f"(available v{entry.available_version} "
                  f"from {entry.checked_via}){detail}")
        else:
            label = entry.status.upper()
            print(f"{label:<8}  {entry.name}{marker}{installed}{detail}")
    summary = report.summary
    print(f"summary: {summary['total']} skill(s) checked, "
          f"{summary['outdated']} outdated, "
          f"{summary['up-to-date']} up-to-date, {summary['ahead']} ahead, "
          f"{summary['unknown']} unknown, {summary['missing']} missing, "
          f"{summary['unrecorded']} unrecorded")
    return 1 if report.any_outdated else 0



def _cmd_pin(args: argparse.Namespace) -> int:
    """Pin installed skills against updates, or list the pins.

    `pin NAME...` marks recorded installs pinned in the lockfile;
    `update` then skips them unless --force. Bare `pin` (or
    `pin --list`) lists the pinned skills instead. Every named skill
    is attempted; already-pinned is a reported no-op, not a failure.
    Exit code is 1 when any named skill could not be pinned.
    """
    target = args.target or str(default_skills_dir())
    if args.list or not args.names:
        if args.list and args.names:
            print("error: pin --list takes no skill names",
                  file=sys.stderr)
            return 2
        pins = list_pins(target)
        if args.json:
            print(json.dumps({
                "target": target,
                "count": len(pins),
                "pinned": [pin.to_dict() for pin in pins],
            }, indent=2))
            return 0
        if not pins:
            print(f"no pinned skills in {target}")
            return 0
        for pin in pins:
            held = pin.pinned_version or pin.version
            version = f" v{held}" if held else ""
            source = f" (from {pin.source})" if pin.source else ""
            detail = f" — {pin.detail}" if pin.detail else ""
            print(f"pinned: {pin.name}{version}{source}{detail}")
        print(f"summary: {len(pins)} pinned skill(s)")
        return 0
    return _run_pin_batch(pin_skills(args.names, target), args.json)


def _cmd_unpin(args: argparse.Namespace) -> int:
    """Remove pins so `update` refreshes those skills again.

    Every named skill is attempted; not-pinned is a reported no-op,
    not a failure. Exit code is 1 when any named skill could not be
    unpinned (no lockfile entry).
    """
    target = args.target or str(default_skills_dir())
    return _run_pin_batch(unpin_skills(args.names, target), args.json)


def _run_pin_batch(report, as_json: bool) -> int:
    if as_json:
        print(json.dumps(report.to_dict(), indent=2))
        return 1 if report.failed else 0
    for result in report.results:
        version = f" v{result.version}" if result.version else ""
        if result.status == "failed":
            print(f"FAIL  {result.name}: {result.error}",
                  file=sys.stderr)
        elif result.changed:
            print(f"{result.status}: {result.name}{version} "
                  f"— {result.detail}")
        else:
            print(f"{result.status}: {result.name}{version} "
                  f"— {result.detail}")
    summary = report.summary
    verb = "pinned" if report.action == "pin" else "unpinned"
    print(f"summary: {summary['changed']} {verb}, "
          f"{summary['unchanged']} unchanged, "
          f"{summary['failed']} failed")
    return 1 if report.failed else 0


def _cmd_bump(args: argparse.Namespace) -> int:
    """Bump installed skills' versions, frontmatter and lockfile.

    `bump NAME... [major|minor|patch]` steps every named skill by
    the same part (default patch; the part goes last, after the
    names). `--set X.Y.Z` sets one skill's exact version instead,
    inserting the version line when it has none. Only the version
    line in SKILL.md changes, and a recorded install's lockfile
    version and SKILL.md hash are refreshed so `verify` stays
    clean. --dry-run reports the would-be versions and writes
    nothing. Every named skill is attempted; exit code is 1 when
    any name failed, 2 for a contradictory invocation.
    """
    names = list(args.names)
    part = None
    if len(names) >= 2 and names[-1] in BUMP_PARTS:
        part = names.pop()
    if part and args.set_version:
        print("error: bump takes either a version part "
              "(major/minor/patch) or --set X.Y.Z, not both",
              file=sys.stderr)
        return 2
    if args.set_version and len(names) > 1:
        print("error: --set names one exact version, so it takes "
              f"one skill at a time — got {len(names)}: "
              + ", ".join(names), file=sys.stderr)
        return 2
    target = args.target or str(default_skills_dir())
    report = bump_skills(names, target, part=part,
                         set_version=args.set_version,
                         dry_run=args.dry_run)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 1 if report.failed else 0
    for result in report.results:
        if result.status == "failed":
            print(f"FAIL  {result.name}: {result.error}",
                  file=sys.stderr)
            continue
        old = f"v{result.old_version}" if result.old_version \
            else "(no version)"
        verb = "would bump" if args.dry_run else result.status
        detail = f" — {result.detail}" if result.detail else ""
        print(f"{verb}: {result.name} {old} -> "
              f"v{result.new_version}{detail}")
    summary = report.summary
    print(f"summary: {summary['bumped']} bumped, "
          f"{summary['failed']} failed")
    if args.dry_run:
        print("dry run: nothing written")
    return 1 if report.failed else 0


def _cmd_verify(args: argparse.Namespace) -> int:
    """Verify skills, archives, bundles, or a whole library.

    With no arguments, or only bare skill names, this is the
    original library check against the hashes recorded at install
    time (--target picks the library). As soon as an argument is a
    path that exists, or looks like one, every argument is checked
    as a path instead: a .skillpack.zip archive or bundle (CRC,
    unsafe/duplicate/symlink entries, manifest and recorded-hash
    agreement), a skill folder (against its parent lockfile), a
    library directory, or a bare name in --target mixed in.
    Read-only throughout.

    Exit code is 0 when everything checks out, 1 when any problem
    is found (drift, missing, corrupt or unsafe archive, manifest
    disagreement), and 2 for a contradictory invocation (--target
    with no bare name for it to apply to). Warnings — unrecorded or
    no-baseline skills, cache junk inside an archive — are reported
    but fail only under --strict.
    """
    paths = list(args.paths)
    legacy = not paths or all(
        is_bare_name(value)
        and not Path(value).expanduser().exists()
        and not Path(value).expanduser().is_symlink()
        for value in paths)
    if not legacy:
        if args.target and not any(is_bare_name(v) for v in paths):
            print("error: --target only applies to bare skill names; "
                  "with explicit paths it has nothing to apply to",
                  file=sys.stderr)
            return 2
        report = verify_paths(paths, target=args.target,
                              strict=args.strict)
        if args.json:
            print(json.dumps(report.to_dict(), indent=2))
            return 0 if report.ok else 1
        labels = {"ok": "OK", "warning": "WARN", "problem": "FAIL"}
        entry_labels = {"ok": "OK", "modified": "MODIFIED",
                        "missing": "MISSING",
                        "no-baseline": "NO-BASELINE",
                        "unrecorded": "UNRECORDED"}
        for result in report.results:
            identity = result.kind
            if result.name and result.kind in {"archive", "bundle",
                                               "skill"}:
                identity += f" {result.name}"
            if result.version:
                identity += f" v{result.version}"
            if result.file_count is not None:
                identity += f", {result.file_count} file(s)"
            print(f"{labels[result.status]:<5} {result.path} "
                  f"({identity})")
            if result.sha256:
                print(f"      sha256: {result.sha256}")
            for entry in result.entries:
                if entry.status != "ok":
                    print(f"      {entry_labels[entry.status]:<12}  "
                          f"{entry.name}")
            for problem in result.problems:
                print(f"      problem: {problem}")
            for warning in result.warnings:
                print(f"      warning: {warning}")
        summary = report.summary
        strict_note = " (strict: warnings fail)" if args.strict else ""
        print(f"summary: {summary['total']} path(s) checked, "
              f"{summary['ok']} ok, {summary['warning']} with "
              f"warnings, {summary['problem']} with "
              f"problems{strict_note}")
        return 0 if report.ok else 1
    directory = args.target or str(default_skills_dir())
    report = verify_library(directory, names=paths or None)
    failed = report.any_modified or report.any_missing or (
        args.strict and any(e.status in {"no-baseline", "unrecorded"}
                            for e in report.entries))
    if args.json:
        payload = report.to_dict()
        payload["strict"] = bool(args.strict)
        payload["ok"] = not failed
        print(json.dumps(payload, indent=2))
        return 1 if failed else 0
    if not report.entries:
        print(f"no skills found in {directory}")
        return 0
    labels = {"ok": "OK", "modified": "MODIFIED", "missing": "MISSING",
              "no-baseline": "NO-BASELINE", "unrecorded": "UNRECORDED"}
    for entry in report.entries:
        print(f"{labels[entry.status]:<12}  {entry.name}")
        for rel in entry.changed:
            print(f"              changed: {rel}")
        for rel in entry.removed:
            print(f"              removed: {rel}")
        for rel in entry.added:
            print(f"              added:   {rel}")
        if entry.detail:
            print(f"              {entry.detail}")
        if entry.status == "modified":
            print(f"              reinstall to restore: "
                  f"skillpack update {entry.name} --force")
    summary = report.summary
    print(f"summary: {summary['total']} skill(s) checked, "
          f"{summary['ok']} ok, {summary['modified']} modified, "
          f"{summary['missing']} missing, "
          f"{summary['no-baseline']} no-baseline, "
          f"{summary['unrecorded']} unrecorded")
    return 1 if failed else 0


def _cmd_related(args: argparse.Namespace) -> int:
    """Recommend installed skills related to one skill, read-only.

    Every other skill is scored transparently: shared declared
    tags (10 points each, case-insensitive), direct references
    either way under `graph`'s definition (8 per direction), and
    shared meaningful description keywords (1 each, capped at 5,
    stopwords removed). Ranked by score, ties by name, each line
    carrying its reasons; the named skill never recommends itself
    and zero scores are dropped, so no match prints a plain
    "no related skills" and exits 0. --limit caps the list
    (default 10); --json emits {directory, name, limit, related}.
    A path-like or unknown name and a missing directory are
    errors, as in `show`.
    """
    target = args.target or str(default_skills_dir())
    report = related_skills(target, args.name, limit=args.limit)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    if not report.related:
        print(f"no related skills for {report.name} in {report.directory}")
        return 0
    print(f"related to {report.name}:")
    for entry in report.related:
        print(f"  {entry.name}  score {entry.score} — "
              + "; ".join(entry.reasons))
    return 0


def _cmd_duplicates(args: argparse.Namespace) -> int:
    """Find near-duplicate installed skills, read-only.

    Every pair is compared three ways: identical normalised
    SKILL.md body hash (exact-body), or description/body
    token-set Jaccard similarity at or above --threshold
    (default 0.8; similar-description / similar-body). Pairs are
    listed strongest first with their reasons and grouped into
    connected clusters. Exit code is 1 when any duplicate pair
    is found (so CI can gate on a redundant library) and 0 when
    the library is clean; --json emits {directory, threshold,
    summary, pairs, groups}.
    """
    directory = args.directory or str(default_skills_dir())
    report = find_duplicates(directory, threshold=args.threshold)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 1 if report.any_duplicates else 0
    if not report.pairs:
        print(f"no duplicate skills found in {report.directory} "
              f"({report.skills} skill(s) checked, "
              f"threshold {report.threshold:.2f})")
        return 0
    for pair in report.pairs:
        print(f"{pair.skills[0]} <-> {pair.skills[1]}  "
              f"similarity {pair.similarity:.2f} — "
              + ", ".join(pair.reasons)
              + f" (description {pair.description_similarity:.2f}, "
              f"body {pair.body_similarity:.2f})")
    for group in report.groups:
        if len(group) > 2:
            print("group: " + ", ".join(group))
    summary = report.summary
    print(f"duplicates: {summary['pairs']} pair(s) in "
          f"{summary['groups']} group(s) "
          f"({summary['exact_body']} exact-body) across "
          f"{summary['skills']} skill(s) checked in {report.directory}")
    return 1


def _cmd_coverage(args: argparse.Namespace) -> int:
    """Report what each installed skill is still missing, read-only.

    Every skill is checked against eight completeness items
    (description, version, author, tags, template, example,
    supporting-files, references) and scored as a percentage
    present; skills list most-incomplete first with their
    missing items, then a library summary counts each item.
    Exit code is 0 by default; --strict exits 1 when any skill
    is incomplete, and --min N exits 1 when any skill scores
    below N (0-100), so CI can gate on a completeness floor.
    --json emits {directory, checks, summary, skills}.
    """
    if args.min is not None and not 0 <= args.min <= 100:
        raise SkillpackError(
            f"--min must be between 0 and 100, got {args.min}")
    directory = args.directory or str(default_skills_dir())
    report = library_coverage(directory)
    failed = ((args.strict and report.any_incomplete)
              or (args.min is not None and any(
                  skill.score < args.min for skill in report.skills)))
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 1 if failed else 0
    if not report.skills:
        print(f"no skills found in {report.directory}")
        return 1 if failed else 0
    for skill in report.skills:
        line = f"  {skill.name}  {skill.score}%"
        if skill.missing:
            line += " — missing: " + ", ".join(skill.missing)
        else:
            line += " — complete"
        print(line)
    summary = report.summary
    by_check = ", ".join(
        f"{check} {count}/{summary['skills']}"
        for check, count in summary["by_check"].items())
    print(f"coverage: {summary['complete']} complete, "
          f"{summary['incomplete']} incomplete, mean "
          f"{summary['mean_score']}% across {summary['skills']} "
          f"skill(s) in {report.directory}")
    print(f"  by check: {by_check}")
    return 1 if failed else 0



def _cmd_catalog(args: argparse.Namespace) -> int:
    """Render the library as one self-contained HTML catalog page.

    Every skill gets a card — name, description, version/author,
    tags, validation status with errors/warnings, file and word
    counts, recorded source — searchable and filterable in the
    browser with inline JS; no external assets or network. All
    user content is HTML-escaped and ordering is deterministic.
    Without -o the page goes to stdout; invalid skills are shown,
    not fatal, so the exit code is 0 whenever the page renders.
    """
    directory = args.directory or str(default_skills_dir())
    report = build_catalog(directory, title=args.title)
    page = report.to_html()
    if args.output:
        destination = Path(args.output).expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(page, encoding="utf-8")
        summary = report.summary
        print(f"catalog: {summary['skills']} skill(s) "
              f"({summary['valid']} valid, {summary['invalid']} invalid) "
              f"from {directory} -> {destination}")
    else:
        print(page, end="")
    return 0



def _cmd_index(args: argparse.Namespace) -> int:
    """Render the library as a deterministic Markdown index table.

    One row per skill — name, description, version, author,
    recorded install source, status — sorted by name with no
    timestamp or local path embedded, so the output can be
    committed as (or pasted into) a README and only diffs when
    the library changes. Pipes and newlines in skill content are
    escaped so a description cannot break the table; invalid
    skills are shown with their errors, not fatal, so the exit
    code is 0 whenever the index renders. Without -o the index
    goes to stdout and nothing is written; --json emits
    {directory, title, summary, skills} instead of Markdown
    (written to the -o file when one is given).
    """
    directory = args.directory or str(default_skills_dir())
    report = build_skill_index(directory, title=args.title)
    text = (json.dumps(report.to_dict(), indent=2) + "\n"
            if args.json else report.to_markdown())
    if args.output:
        destination = Path(args.output).expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
        summary = report.summary
        print(f"index: {summary['skills']} skill(s) "
              f"({summary['valid']} valid, {summary['invalid']} invalid) "
              f"from {directory} -> {destination}")
    else:
        print(text, end="")
    return 0


def _cmd_changelog(args: argparse.Namespace) -> int:
    """Render what changed between two library snapshots.

    Each side is a skills directory, a freeze file, or a lockfile,
    in any combination — freeze before an upgrade round, then
    changelog the freeze file against the live library. Added,
    removed, and changed skills (version with upgrade/downgrade
    direction, recorded source, pin state, description) render as
    deterministic Markdown for release notes; fields a snapshot
    shape cannot know (a freeze file has no pin state, an
    unrecorded folder no source) never report as changed. Without
    -o the changelog goes to stdout and nothing is written; --json
    emits {title, old, new, summary, any_changes, added, removed,
    changed, unchanged}. Exit code is 0 whenever the changelog
    renders, unless --check gates on it: 1 when anything changed,
    so CI can fail on library drift.
    """
    report = build_changelog(args.old, args.new, title=args.title)
    text = (json.dumps(report.to_dict(), indent=2) + "\n"
            if args.json else report.to_markdown())
    if args.output:
        destination = Path(args.output).expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
        summary = report.summary
        print(f"changelog: {summary['added']} added, "
              f"{summary['removed']} removed, "
              f"{summary['changed']} changed, "
              f"{summary['unchanged']} unchanged "
              f"({report.old.kind} -> {report.new.kind}) "
              f"-> {destination}")
    else:
        print(text, end="")
    return 1 if args.check and report.any_changes else 0


def _cmd_readme(args: argparse.Namespace) -> int:
    """Generate a README.md for a skill, or every skill in a library.

    PATH is one skill folder (it contains SKILL.md) or a library
    directory whose subfolders containing SKILL.md are its skills.
    The README comes from the frontmatter — title, description,
    version/author/tags when declared — plus a generic install
    hint and a file listing with sizes (caches excluded, the
    README never lists itself); output is deterministic and user
    content is Markdown-escaped. Without --write nothing is
    written: a single skill's README goes to stdout, a library
    previews each README under an HTML-comment separator. --write
    writes README.md into each skill folder, refusing to
    overwrite an existing one (reported skipped) unless --force.
    --json emits {path, kind, summary, skills} with each skill's
    status (generated/written/skipped) instead of Markdown. An
    invalid skill still gets a README, with a Validation section
    listing its errors. Exit code: 0 when every skill is valid
    and nothing was skipped, 1 when any skill is invalid, any
    README was skipped, or PATH is not a skill/library.
    """
    report = (write_readme(args.path, force=args.force)
              if args.write else build_readme(args.path))
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    elif args.write:
        for skill in report.skills:
            note = skill.status
            if skill.reason:
                note += f": {skill.reason}"
            if not skill.ok:
                note += "; invalid — see the Validation section"
            print(f"readme: {skill.name} -> {skill.readme_path} "
                  f"({note})")
        summary = report.summary
        print(f"readme: {summary['skills']} skill(s), "
              f"{summary['written']} written, "
              f"{summary['skipped']} skipped, "
              f"{summary['invalid']} invalid")
    elif report.kind == "skill":
        print(report.skills[0].markdown, end="")
    else:
        for skill in report.skills:
            label = " ".join(skill.name.splitlines()) \
                .replace("--", "- -").replace(">", "")
            print(f"<!-- skillpack readme: {label} -->")
            print(skill.markdown, end="")
    summary = report.summary
    return 1 if summary["invalid"] or summary["skipped"] else 0


def _cmd_fmt(args: argparse.Namespace) -> int:
    """Format SKILL.md frontmatter into the canonical shape.

    PATH is one skill folder or a library directory. Fields are
    reordered (name, description, version, author, tags, then the
    rest alphabetically), lists become flow style, quoting is
    normalised, exactly one blank line follows the frontmatter,
    line endings become LF, and the file ends with one newline;
    the instruction body is otherwise untouched. By default
    changed files are rewritten in place (already-canonical files
    are not touched). --check writes nothing and exits 1 when any
    skill would change, for CI; --diff implies --check and prints
    a unified diff per changed skill. Skills whose frontmatter
    does not parse, contains comments formatting would drop, or
    would need writing through a symlink are reported as errors
    and left untouched, without stopping the rest. --json emits
    {path, kind, check, any_changes, summary, skills}. Exit code:
    0 when every skill is canonical or was written, 1 on any
    error, or under --check/--diff when anything would change.
    """
    report = format_skills(args.path,
                           write=not (args.check or args.diff))
    if args.json:
        print(json.dumps(report.to_dict(include_diff=args.diff),
                         indent=2))
    else:
        for skill in report.skills:
            if skill.status == "error":
                print(f"fmt: {skill.name}: error: {skill.error}")
            elif skill.changed:
                verb = ("would reformat" if report.check
                        else "reformatted")
                print(f"fmt: {skill.name}: {verb} "
                      f"({'; '.join(skill.changes)})")
                if args.diff:
                    print(skill.diff, end="")
            else:
                print(f"fmt: {skill.name}: already canonical")
        summary = report.summary
        print(f"fmt: {summary['skills']} skill(s), "
              f"{summary['unchanged']} unchanged, "
              f"{summary['changed']} changed, "
              f"{summary['written']} written, "
              f"{summary['errors']} error(s)")
    if report.summary["errors"]:
        return 1
    return 1 if report.check and report.any_changes else 0


def _cmd_toc(args: argparse.Namespace) -> int:
    """Generate a Markdown table of contents from SKILL.md headings.

    PATH is one skill folder or a library directory. Entries are
    the H2 headings down to --max-depth (default 3), rendered as a
    nested list of GitHub anchor links (lowercase, punctuation
    stripped, spaces to hyphens, repeated headings suffixed
    -1/-2 in document order, counting the H1 and deeper headings
    as GitHub does); headings in fenced code blocks, frontmatter,
    or an existing TOC block are skipped. By default the TOC is
    only printed (a library prints each skill's TOC under an HTML
    comment separator) and nothing is written. --write inserts or
    refreshes the block between <!-- skillpack:toc --> and
    <!-- /skillpack:toc --> markers in each SKILL.md, creating it
    after the H1 when absent; it is idempotent, writes atomically,
    and a skill with malformed markers or a symlinked folder/file
    is reported as an error and left untouched, without stopping
    the rest. --json emits {path, kind, write, max_depth, summary,
    skills}. Exit code: 0 when every skill printed or was
    written/unchanged, 1 on any error or a bad PATH/--max-depth.
    """
    report = generate_toc(args.path, write=args.write,
                          max_depth=args.max_depth)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    elif report.write:
        for skill in report.skills:
            if skill.status == "error":
                print(f"toc: {skill.name}: error: {skill.error}")
            elif skill.status == "written":
                print(f"toc: {skill.name}: written "
                      f"({len(skill.entries)} entr"
                      f"{'y' if len(skill.entries) == 1 else 'ies'})")
            else:
                print(f"toc: {skill.name}: already up to date")
        summary = report.summary
        print(f"toc: {summary['skills']} skill(s), "
              f"{summary['entries']} entries, "
              f"{summary['written']} written, "
              f"{summary['unchanged']} unchanged, "
              f"{summary['errors']} error(s)")
    elif report.kind == "skill":
        skill = report.skills[0]
        if skill.status == "error":
            print(f"toc: {skill.name}: error: {skill.error}")
        else:
            print(skill.markdown, end="")
    else:
        for skill in report.skills:
            if skill.status == "error":
                print(f"toc: {skill.name}: error: {skill.error}")
                continue
            label = " ".join(skill.name.splitlines()) \
                .replace("--", "- -").replace(">", "")
            print(f"<!-- skillpack toc: {label} -->")
            print(skill.markdown, end="")
    return 1 if report.summary["errors"] else 0

def _cmd_prompt(args: argparse.Namespace) -> int:
    """Render a skill (or library) as one paste-ready prompt.

    PATH is one skill folder or a library directory. The prompt is
    the frontmatter summary (name, description, version/author/tags
    when declared) plus the SKILL.md instruction body, then every
    supporting text file inlined in a fenced block sorted by path —
    for assistants that cannot load skill folders. Hidden files,
    symlinks, binary files, and files over --max-file-bytes are
    listed as omitted with their size, never inlined or truncated;
    --no-files lists supporting files by name only. A skill whose
    frontmatter does not parse still renders, whole file included
    with a note. By default the prompt goes to stdout and nothing
    is written; -o writes it (or the --json report) to a file and
    prints a one-line summary. Errors go to stderr so stdout stays
    paste-clean. Exit code: 0 when every skill rendered, 1 on any
    error or a bad PATH/--max-file-bytes.
    """
    report = build_prompt(args.path,
                          include_files=not args.no_files,
                          max_file_bytes=args.max_file_bytes)
    text = (json.dumps(report.to_dict(), indent=2) + "\n"
            if args.json else report.markdown)
    for skill in report.skills:
        if skill.status == "error":
            print(f"prompt: {skill.name}: error: {skill.error}",
                  file=sys.stderr)
    if args.output:
        destination = Path(args.output).expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(text, encoding="utf-8")
        summary = report.summary
        print(f"prompt: {summary['ok']} skill(s), "
              f"{summary['files_included']} file(s) inlined, "
              f"{summary['files_omitted']} omitted, "
              f"{summary['characters']} characters, "
              f"{summary['errors']} error(s) -> {destination}")
    elif text:
        print(text, end="")
    return 1 if report.summary["errors"] else 0


def _cmd_tree(args: argparse.Namespace) -> int:
    """Draw a skill folder or library as a visual tree.

    PATH (default: current directory) is one skill folder or a
    library directory. Skills carry a valid/invalid mark with
    version/author when declared; supporting files nest underneath,
    folders before files, deterministically sorted. Symlinks are
    shown as ``name -> target`` and never followed; caches are
    excluded. --depth N limits levels below the root (cut-off
    folders get a ``…`` line); --sizes annotates files and folder
    totals. Nothing is written. Exit code: 0 when every skill is
    valid, 1 when any skill is invalid or PATH/--depth is bad.
    """
    report = build_tree(args.path, depth=args.depth, sizes=args.sizes)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_tree(report), end="")
    return 1 if report.summary["invalid"] else 0


def _cmd_links(args: argparse.Namespace) -> int:
    """Inventory and check every Markdown link in PATH.

    Every inline, reference-style, autolink, and HTML <a href>
    link (image references included, marked as images) in every
    Markdown file under PATH (a single Markdown file, one skill
    folder, or a library directory; default: current directory)
    is classified relative / external http(s) / anchor-only /
    mailto / other scheme, with reference definitions inventoried
    and their uses counted. Relative targets (fragment/query
    stripped, URL-decoded) must exist on disk; fragments on
    Markdown targets must match a heading (GitHub slug rules);
    external links are listed but never fetched. Broken relative
    targets, empty destinations, empty/broken fragments,
    unresolved or duplicate references, and symlink-reached
    targets are reported as issues. Frontmatter, fenced code,
    code spans, and HTML comments are skipped. Symlinks are
    never followed, caches excluded. Without -o nothing is
    written; -o FILE writes the text (or --json) report
    atomically and refuses to overwrite a scanned source file.
    Exit 1 when a file cannot be read or PATH is bad; --strict
    also exits 1 when any link issue exists, for CI.
    """
    report = build_links(args.path)
    if args.output:
        destination = write_links(report, args.output,
                                  as_json=args.json)
        summary = report.summary
        print(f"links: {summary['total']} link(s) in "
              f"{summary['files']} file(s), "
              f"{summary['broken']} broken, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_links(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_outline(args: argparse.Namespace) -> int:
    """Outline headings and section word counts.

    PATH is a single Markdown file, one skill folder, or a library
    directory; every Markdown file under a folder is outlined.
    Headings nest as a tree with GitHub anchors (duplicates
    suffixed) and own/total word counts per section; frontmatter,
    fenced code, and reference definitions do not count.
    --max-depth N (1-6, default 6) limits listed headings, hidden
    deeper words still roll into ancestor totals. Symlinks are
    never followed, caches excluded, nothing written. Exit 1 when
    a file cannot be read or PATH/--max-depth is bad.
    """
    report = build_outline(args.path, max_depth=args.max_depth)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_outline(report), end="")
    return 1 if report.summary["errors"] else 0


def _cmd_codeblocks(args: argparse.Namespace) -> int:
    """Extract fenced code blocks from Markdown.

    PATH is a single Markdown file, one skill folder, or a library
    directory; every Markdown file under a folder is scanned. Each
    block reports its source file, line range, language (first word
    of the info string), line/byte counts, and the code itself;
    --lang LANG keeps only that language (case-insensitive,
    --lang "" only unlabeled). Unclosed fences run to end of file
    and are flagged. Symlinks are never followed, caches excluded.
    Without -o the report goes to stdout and nothing is written;
    -o writes it (or the --json report) atomically and prints a
    one-line summary. Exit 1 when a file cannot be read or PATH
    is bad.
    """
    report = build_codeblocks(args.path, lang=args.lang)
    if args.output:
        destination = write_codeblocks(report, args.output,
                                       as_json=args.json)
        summary = report.summary
        print(f"codeblocks: {summary['blocks']} code block(s) in "
              f"{summary['files']} file(s), {summary['lines']} "
              f"line(s), {summary['bytes']} byte(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_codeblocks(report), end="")
    return 1 if report.summary["errors"] else 0


def _cmd_dupfiles(args: argparse.Namespace) -> int:
    """Find duplicate file contents in a skill or library.

    Every regular file under PATH (default: current directory) is
    grouped by identical content: same-size files are hashed
    (SHA-256), groups report copies, size, and wasted bytes (hard
    links waste nothing). Symlinks are never followed, caches
    excluded, nothing written. Exit 1 when a file cannot be read
    or PATH is bad; --strict also exits 1 when any duplicate
    group is found, for CI.
    """
    report = find_duplicate_files(args.path)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_dupfiles(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_duplicates else 0


def _cmd_tables(args: argparse.Namespace) -> int:
    """Extract Markdown tables from a file, skill, or library.

    Every GitHub-flavoured table in every Markdown file under PATH
    is extracted with headers, alignments, and body rows (escaped
    and code-span pipes are cell text; frontmatter and fenced code
    are skipped). Ragged rows are padded/truncated to the header
    width, and that, a delimiter row of the wrong width, and
    empty/duplicate headers are reported as issues. Symlinks are
    never followed, caches excluded. Without -o nothing is
    written; -o FILE writes the text (or --json) report
    atomically. Exit 1 when a file cannot be read or PATH is bad;
    --strict also exits 1 when any table has an issue, for CI.
    """
    report = build_tables(args.path)
    if args.output:
        destination = write_tables(report, args.output,
                                   as_json=args.json)
        summary = report.summary
        print(f"tables: {summary['tables']} table(s) in "
              f"{summary['files']} file(s), {summary['rows']} "
              f"row(s), {summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_tables(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_images(args: argparse.Namespace) -> int:
    """Extract Markdown image references from a file, skill, or library.

    Every inline, reference-style, and HTML <img> image in every
    Markdown file under PATH is extracted with alt text, source,
    title, and local/remote classification (frontmatter, fenced
    code, code spans, and HTML comments are skipped; remote
    images are never fetched). Missing/empty/generic alt text,
    alt text repeating the file name, empty or unresolved
    sources, unsupported schemes, broken local paths, local
    paths that are not image files, and images reached through
    a symlink are reported as issues. Symlinks are never
    followed, caches excluded. Without -o nothing is written;
    -o FILE writes the text (or --json) report atomically.
    Exit 1 when a file cannot be read or PATH is bad; --strict
    also exits 1 when any image has an issue, for CI.
    """
    report = build_images(args.path)
    if args.output:
        destination = write_images(report, args.output,
                                   as_json=args.json)
        summary = report.summary
        print(f"images: {summary['images']} image(s) in "
              f"{summary['files']} file(s), {summary['local']} "
              f"local, {summary['remote']} remote, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_images(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_todos(args: argparse.Namespace) -> int:
    """Inventory TODO/FIXME/XXX/HACK/NOTE markers in PATH.

    Every marker in every Markdown file under PATH (a single
    Markdown file, one skill folder, or a library directory) is
    listed with file, line, column, kind, optional owner, text,
    and context (prose, fenced code, HTML comment, or
    frontmatter — all scanned; inline code spans in prose are
    mentions, not markers, and are skipped). Uppercase markers
    only. Symlinks are never followed, caches excluded. Without
    -o nothing is written; -o FILE writes the text (or --json)
    report atomically and refuses to overwrite a scanned source
    file. Exit 1 when a file cannot be read or PATH is bad;
    --strict also exits 1 when any TODO or FIXME is found, for
    CI (XXX/HACK/NOTE never fail it alone).
    """
    report = build_todos(args.path)
    if args.output:
        destination = write_todos(report, args.output,
                                  as_json=args.json)
        summary = report.summary
        print(f"todos: {summary['markers']} marker(s) in "
              f"{summary['files']} file(s), "
              f"{summary['actionable']} actionable, "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_todos(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_actionable else 0


def _cmd_anchors(args: argparse.Namespace) -> int:
    """Verify internal #anchor links in PATH against its headings.

    Every fragment link in every Markdown file under PATH (a
    single Markdown file, one skill folder, or a library
    directory) is checked against the target file's headings
    using GitHub slug rules, duplicate headings suffixed -1/-2
    and reported; inline, reference-style, and HTML <a href>
    spellings all count, explicit HTML id/name anchors are valid
    targets, and cross-file links to other Markdown files are
    checked against those files. Frontmatter, fenced code, code
    spans, and HTML comments are skipped; external, site-root,
    non-Markdown, image, and footnote links are ignored.
    Symlinks are never followed, caches excluded. Without -o
    nothing is written; -o FILE writes the text (or --json)
    report atomically and refuses to overwrite a scanned source
    file. Exit 1 when a file cannot be read or PATH is bad;
    --strict also exits 1 when any issue exists (broken anchor,
    duplicate heading, empty fragment, missing target file,
    unresolved reference), for CI.
    """
    report = build_anchors(args.path)
    if args.output:
        destination = write_anchors(report, args.output,
                                    as_json=args.json)
        summary = report.summary
        print(f"anchors: {summary['links']} anchor link(s) in "
              f"{summary['files']} file(s), "
              f"{summary['broken']} broken, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_anchors(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_footnotes(args: argparse.Namespace) -> int:
    """Inventory Markdown footnotes in PATH and check them.

    Every [^label] reference in every Markdown file under PATH (a
    single Markdown file, one skill folder, or a library
    directory) is checked against that file's own [^label]: text
    definitions (indented continuations included, labels
    case-insensitive, first definition wins), and each referenced
    definition is numbered by first-reference order, as a renderer
    numbers it. Frontmatter, fenced code, code spans, and HTML
    comments are skipped. Symlinks are never followed, caches
    excluded. Without -o nothing is written; -o FILE writes the
    text (or --json) report atomically and refuses to overwrite a
    scanned source file. Exit 1 when a file cannot be read or
    PATH is bad; --strict also exits 1 when any issue exists
    (undefined reference, unused, duplicate, or empty definition,
    empty or whitespace-bearing label), for CI.
    """
    report = build_footnotes(args.path)
    if args.output:
        destination = write_footnotes(report, args.output,
                                      as_json=args.json)
        summary = report.summary
        print(f"footnotes: {summary['references']} reference(s), "
              f"{summary['definitions']} definition(s) in "
              f"{summary['files']} file(s), "
              f"{summary['undefined']} undefined, "
              f"{summary['unused_definitions']} unused, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_footnotes(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_headings(args: argparse.Namespace) -> int:
    """Inventory Markdown headings in PATH and check hierarchy.

    Every ATX and single-line Setext heading in every Markdown
    file under PATH (a single Markdown file, one skill folder, or
    a library directory) is listed indented by level, and the
    hierarchy is checked per file: deepening by more than one
    level from the previous heading (h1 straight to h3) is a
    skipped level, a second h1 in one file is reported, and an
    empty heading is reported; jumping back up any number of
    levels is fine, and the first heading sets the starting
    level. Frontmatter, fenced code, and HTML comments are
    skipped. Symlinks are never followed, caches excluded.
    Without -o nothing is written; -o FILE writes the text (or
    --json) report atomically and refuses to overwrite a scanned
    source file. Exit 1 when a file cannot be read or PATH is
    bad; --strict also exits 1 when any issue exists (skipped
    level, multiple h1, empty heading), for CI.
    """
    report = build_headings(args.path)
    if args.output:
        destination = write_headings(report, args.output,
                                     as_json=args.json)
        summary = report.summary
        print(f"headings: {summary['headings']} heading(s) in "
              f"{summary['files']} file(s), "
              f"{summary['skipped_levels']} skipped level(s), "
              f"{summary['multiple_h1']} multiple h1(s), "
              f"{summary['empty_headings']} empty, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_headings(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_lists(args: argparse.Namespace) -> int:
    """Inventory Markdown lists in PATH and check list health.

    Every bullet and ordered item in every Markdown file under
    PATH (a single Markdown file, one skill folder, or a library
    directory) is listed indented by depth, and the lists are
    checked per file: an item with no text, an ordered numbering
    break measured from each list's own start number, bullet
    markers mixed at the same indent in one file, and task-list
    checkbox defects ([y], [xx], [x]run into its text; [ ], [],
    and [x] are valid) are issues. Frontmatter, fenced and
    indented code, blockquotes, thematic breaks, and HTML
    comments are skipped. Symlinks are never followed, caches
    excluded. Without -o nothing is written; -o FILE writes the
    text (or --json) report atomically and refuses to overwrite
    a scanned source file. Exit 1 when a file cannot be read or
    PATH is bad; --strict also exits 1 when any issue exists
    (empty item, numbering break, mixed marker, bad checkbox),
    for CI.
    """
    report = build_lists(args.path)
    if args.output:
        destination = write_lists(report, args.output,
                                  as_json=args.json)
        summary = report.summary
        print(f"lists: {summary['items']} item(s) in "
              f"{summary['files']} file(s), "
              f"{summary['empty_items']} empty, "
              f"{summary['numbering_breaks']} numbering break(s), "
              f"{summary['mixed_markers']} mixed marker(s), "
              f"{summary['bad_checkboxes']} bad checkbox(es), "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_lists(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_blockquotes(args: argparse.Namespace) -> int:
    """Inventory Markdown blockquotes in PATH and check quote health.

    Every blockquote in every Markdown file under PATH (a single
    Markdown file, one skill folder, or a library directory) is
    listed with its line range, depth, and text, and the quotes
    are checked per file: a quote with no text, a nesting depth
    jump (starting at >>, or > straight to >>>), a marker run
    into its text (>text), and GitHub alert markers that are
    unknown ([!FOO], [!note]) or misplaced (not alone on the
    first quoted line at depth 1) are issues. Frontmatter,
    fenced and indented code, and HTML comments are skipped.
    Symlinks are never followed, caches excluded. Without -o
    nothing is written; -o FILE writes the text (or --json)
    report atomically and refuses to overwrite a scanned source
    file. Exit 1 when a file cannot be read or PATH is bad;
    --strict also exits 1 when any issue exists (empty quote,
    depth jump, missing space, unknown or misplaced alert),
    for CI.
    """
    report = build_blockquotes(args.path)
    if args.output:
        destination = write_blockquotes(report, args.output,
                                        as_json=args.json)
        summary = report.summary
        print(f"blockquotes: {summary['blockquotes']} blockquote(s) in "
              f"{summary['files']} file(s), "
              f"{summary['quoted_lines']} quoted line(s), "
              f"{summary['nested']} nested, "
              f"{summary['alerts']} alert(s), "
              f"{summary['empty']} empty, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_blockquotes(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_emphasis(args: argparse.Namespace) -> int:
    """Inventory Markdown emphasis in PATH and check span health.

    Every emphasis span in every Markdown file under PATH (a
    single Markdown file, one skill folder, or a library
    directory) is listed with its line range, marker, kind,
    and text, and the spans are checked per file: a marker
    that never pairs up (**bold with no close, or a stray
    word**), empty emphasis (****, ** **, * *, ~~ ~~), and a
    span crossing a blank line are issues. Markdown flanking
    rules keep ordinary prose clean: 2 * 3, a * bullet, and
    snake_case names are not emphasis, and an underscore run
    standing alone is a template fill-in blank. Frontmatter,
    fenced code, same-line code spans, HTML comments, and
    escaped markers are skipped. Symlinks are never followed,
    caches excluded. Without -o nothing is written; -o FILE
    writes the text (or --json) report atomically and refuses
    to overwrite a scanned source file. Exit 1 when a file
    cannot be read or PATH is bad; --strict also exits 1 when
    any issue exists (unbalanced, empty, or blank-line span),
    for CI.
    """
    report = build_emphasis(args.path)
    if args.output:
        destination = write_emphasis(report, args.output,
                                     as_json=args.json)
        summary = report.summary
        print(f"emphasis: {summary['spans']} span(s) in "
              f"{summary['files']} file(s), "
              f"{summary['bold']} bold, "
              f"{summary['italic']} italic, "
              f"{summary['bold_italic']} bold+italic, "
              f"{summary['strikethrough']} strikethrough, "
              f"{summary['empty']} empty, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_emphasis(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_inline_code(args: argparse.Namespace) -> int:
    """Inventory Markdown inline code in PATH and check span health.

    Every inline code span in every Markdown file under PATH
    (a single Markdown file, one skill folder, or a library
    directory) is listed with its line range, column,
    backtick count, and text, and the spans are checked per
    file: a backtick run that never pairs up (`code with no
    close), an empty code span (` `), and a span crossing a
    blank line are issues. Pairing follows Markdown's rule —
    a run closes only on a run of exactly the same length,
    so ``code with a ` tick`` is one double span.
    Frontmatter, fenced code, HTML comments, and escaped
    backticks are skipped. Symlinks are never followed,
    caches excluded. Without -o nothing is written; -o FILE
    writes the text (or --json) report atomically and refuses
    to overwrite a scanned source file. Exit 1 when a file
    cannot be read or PATH is bad; --strict also exits 1 when
    any issue exists (unbalanced, empty, or blank-line span),
    for CI.
    """
    report = build_inline_code(args.path)
    if args.output:
        destination = write_inline_code(report, args.output,
                                        as_json=args.json)
        summary = report.summary
        print(f"inline-code: {summary['spans']} span(s) in "
              f"{summary['files']} file(s), "
              f"{summary['single']} single, "
              f"{summary['double']} double, "
              f"{summary['longer']} longer, "
              f"{summary['empty']} empty, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_inline_code(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_entities(args: argparse.Namespace) -> int:
    """Inventory Markdown/HTML entities in PATH and check health.

    Every entity in every Markdown file under PATH (a single
    Markdown file, one skill folder, or a library directory)
    is listed with its line, column, kind (named, numeric, or
    hex), text as written, and decoded character, and the
    entities are checked per file: an unknown named entity
    (&foo;), a malformed numeric/hex entity (&#;, &#xZZ;,
    &#12a;, &123;, an out-of-range code point), a missing
    semicolon where one was clearly intended (&copy, &#169),
    and a bare ampersand that should be &amp; (Tom & Jerry)
    are issues. Ordinary prose stays clean: M&E and R&D are
    abbreviations, a query string (?a=1&b=2) in a link
    destination, autolink, bare URL, reference definition, or
    href/src attribute is a URL, and && is an operator.
    Frontmatter, fenced code, inline code, HTML comments,
    and escaped ampersands are skipped. Symlinks are never
    followed, caches excluded. Without -o nothing is written;
    -o FILE writes the text (or --json) report atomically and
    refuses to overwrite a scanned source file. Exit 1 when a
    file cannot be read or PATH is bad; --strict also exits 1
    when any issue exists, for CI.
    """
    report = build_entities(args.path)
    if args.output:
        destination = write_entities(report, args.output,
                                     as_json=args.json)
        summary = report.summary
        print(f"entities: {summary['entities']} entities in "
              f"{summary['files']} file(s), "
              f"{summary['named']} named, "
              f"{summary['numeric']} numeric, "
              f"{summary['hex']} hex, "
              f"{summary['valid']} valid, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_entities(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_strikethrough(args: argparse.Namespace) -> int:
    """Inventory Markdown strikethrough in PATH and check health.

    Every strikethrough span in every Markdown file under
    PATH (a single Markdown file, one skill folder, or a
    library directory) is listed with its line range, column,
    marker, kind (single, double, or longer), and text, and
    the spans are checked per file: a marker that never pairs
    up (~~old with no close, or a stray old~~), an empty span
    (~~~~ standing alone, ~~ ~~), a span crossing a blank
    line, markers with a space against the text (~~ old~~,
    which strict renderers leave literal), a marker run
    longer than ~~ (~~~old~~~ inline), and a paired single
    tilde hugging a word (~old~, which some renderers strike,
    some show as a subscript, and some leave standing) are
    issues. Ordinary tildes stay clean: an approximation
    (~10s, ~5 to ~10), a range (5~10), a home path (~/bin),
    and an intraword subscript (H~2~O) are not
    strikethrough. Frontmatter, fenced code, inline code,
    HTML comments, URLs, and escaped tildes are skipped.
    Symlinks are never followed, caches excluded. Without -o
    nothing is written; -o FILE writes the text (or --json)
    report atomically and refuses to overwrite a scanned
    source file. Exit 1 when a file cannot be read or PATH is
    bad; --strict also exits 1 when any issue exists, for CI.
    """
    report = build_strikethrough(args.path)
    if args.output:
        destination = write_strikethrough(report, args.output,
                                          as_json=args.json)
        summary = report.summary
        print(f"strikethrough: {summary['spans']} span(s) in "
              f"{summary['files']} file(s), "
              f"{summary['double']} double, "
              f"{summary['single']} single, "
              f"{summary['longer']} longer, "
              f"{summary['empty']} empty, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_strikethrough(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0

def _cmd_autolinks(args: argparse.Namespace) -> int:
    """Inventory Markdown autolinks in PATH and check health.

    Every autolink in every Markdown file under PATH (a
    single Markdown file, one skill folder, or a library
    directory) is listed with its line, column, text as
    written, kind (uri, email, bare-url, bare-email, or
    empty), target, and whether it is a well-formed
    spelling, and the entries are checked per file: an
    empty <> pair, a malformed angle autolink (a missing
    scheme <example.com>, a space inside
    <https://example.com/a b>, a missing closing bracket,
    a scheme with no address after it), an invalid email
    autolink (<name@example>, <name@>, <mailto:nope>), and
    a bare URL or email address in prose
    (https://example.com, www.example.com,
    name@example.com — linked by some renderers, plain
    text in others) are issues. Ordinary angle brackets
    stay clean: a template placeholder (<character name>),
    a comparison (a < b), a generic (List<String>), and an
    HTML tag with its attributes are not autolinks, and a
    bare domain with no www. is left alone. Existing proper
    links and images, reference links and definitions,
    frontmatter, fenced code, inline code, HTML comments,
    and escaped brackets are skipped. Symlinks are never
    followed, caches excluded. Without -o nothing is
    written; -o FILE writes the text (or --json) report
    atomically and refuses to overwrite a scanned source
    file. Exit 1 when a file cannot be read or PATH is
    bad; --strict also exits 1 when any issue exists, for
    CI.
    """
    report = build_autolinks(args.path)
    if args.output:
        destination = write_autolinks(report, args.output,
                                      as_json=args.json)
        summary = report.summary
        print(f"autolinks: {summary['autolinks']} autolink(s) in "
              f"{summary['files']} file(s), "
              f"{summary['uri']} uri, "
              f"{summary['email']} email, "
              f"{summary['bare_urls']} bare-url, "
              f"{summary['bare_emails']} bare-email, "
              f"{summary['empty']} empty, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_autolinks(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0

def _cmd_math(args: argparse.Namespace) -> int:
    """Inventory Markdown math in PATH and check health.

    Every math span in every Markdown file under PATH (a
    single Markdown file, one skill folder, or a library
    directory) is listed with its line range, column,
    delimiter, kind (inline, display, or longer), and text,
    and the spans are checked per file: an unbalanced
    delimiter ($$x + y with no closing $$, $x + y with no
    closing $, or a stray x + y$), an empty span ($$$$,
    $$ $$, $ $), an inline span crossing a blank line,
    spaces just inside inline delimiters ($ x + y$,
    $x + y $ — strict renderers leave those dollars
    standing), and a delimiter run longer than $$ ($$$x$$$)
    are issues. Plain currency stays clean: a closing $
    immediately followed by a digit never closes inline
    math, so $5 and $10 and $5-$10 are amounts, a lone
    amount ($5.00, $1,000, $5 million) is money, and a
    digit-led dollar whose would-be span is an amount
    followed by prose ($5 and $x$) is money while the
    second pair is math; a tight digit-led span ($5$,
    $2x + 1$) is a formula, because currency needs no
    closing dollar. Variable mentions ($HOME and $PATH,
    $name and $other), frontmatter, fenced code, inline
    code, HTML comments, URLs, and escaped dollars are
    skipped. Symlinks are never followed, caches excluded.
    Without -o nothing is written; -o FILE writes the text
    (or --json) report atomically and refuses to overwrite
    a scanned source file. Exit 1 when a file cannot be
    read or PATH is bad; --strict also exits 1 when any
    issue exists, for CI.
    """
    report = build_math(args.path)
    if args.output:
        destination = write_math(report, args.output,
                                as_json=args.json)
        summary = report.summary
        print(f"math: {summary['spans']} span(s) in "
              f"{summary['files']} file(s), "
              f"{summary['inline']} inline, "
              f"{summary['display']} display, "
              f"{summary['longer']} longer, "
              f"{summary['empty']} empty, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_math(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0

def _cmd_highlights(args: argparse.Namespace) -> int:
    """Inventory Markdown highlights in PATH and check health.

    Every highlight span in every Markdown file under PATH
    (a single Markdown file, one skill folder, or a library
    directory) is listed with its line range, column,
    marker, kind (double or longer), and text, and the
    spans are checked per file: an unbalanced marker
    (==key point with no close, or a stray key point==), an
    empty span (==== standing alone, or == ==), a span
    crossing a blank line, markers with a space against the
    text (== key==, ==key == — strict renderers leave those
    equals signs standing), and a marker run longer than ==
    (===key===) are issues. A single = is always left alone
    (x = 1, a setext heading underline), and so is an
    unpaired spaced comparison (a == b, a === b) or an
    operator spelling (!==, ==>); frontmatter, fenced code,
    inline code, HTML comments, URLs, and escaped equals
    signs are skipped. Symlinks are never followed, caches
    excluded. Without -o nothing is written; -o FILE writes
    the text (or --json) report atomically and refuses to
    overwrite a scanned source file. Exit 1 when a file
    cannot be read or PATH is bad; --strict also exits 1
    when any issue exists, for CI.
    """
    report = build_highlights(args.path)
    if args.output:
        destination = write_highlights(report, args.output,
                                       as_json=args.json)
        summary = report.summary
        print(f"highlights: {summary['spans']} span(s) in "
              f"{summary['files']} file(s), "
              f"{summary['double']} double, "
              f"{summary['longer']} longer, "
              f"{summary['empty']} empty, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_highlights(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0

def _cmd_superscripts(args: argparse.Namespace) -> int:
    """Inventory Markdown superscripts in PATH and check health.

    Every superscript span in every Markdown file under PATH
    (a single Markdown file, one skill folder, or a library
    directory) is listed with its line range, column,
    marker, kind (single or longer), and text, and the
    spans are checked per file: an unbalanced marker
    (^2 with no close, or a stray 2^), an empty span (^^
    standing alone, or ^ ^), a span crossing a blank line,
    markers with a space against the text (^ 2^, ^2 ^ —
    strict renderers leave those carets standing), and a
    marker run longer than ^ (^^2^^) are issues. Footnote
    labels ([^1]), exponent notation (2^10), and an
    unpaired spaced caret (a ^ b) are left alone;
    frontmatter, fenced code, inline code, HTML comments
    and tags, URLs, and escaped carets are skipped.
    Symlinks are never followed, caches excluded. Without
    -o nothing is written; -o FILE writes the text (or
    --json) report atomically and refuses to overwrite a
    scanned source file. Exit 1 when a file cannot be read
    or PATH is bad; --strict also exits 1 when any issue
    exists, for CI.
    """
    report = build_superscripts(args.path)
    if args.output:
        destination = write_superscripts(report, args.output,
                                        as_json=args.json)
        summary = report.summary
        print(f"superscripts: {summary['spans']} span(s) in "
              f"{summary['files']} file(s), "
              f"{summary['single']} single, "
              f"{summary['longer']} longer, "
              f"{summary['empty']} empty, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_superscripts(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_subscripts(args: argparse.Namespace) -> int:
    """Inventory Markdown subscripts in PATH and check health.

    Every subscript span in every Markdown file under PATH
    (a single Markdown file, one skill folder, or a library
    directory) is listed with its line range, column,
    marker, kind (single or longer), and text, and the
    spans are checked per file: an unbalanced marker
    (H~2 with no close, or a stray 2~), an empty span
    (~ ~, or ~~~ standing alone), a span crossing a blank
    line, markers with a space against the text (~ 2~,
    ~2 ~ — strict renderers leave those tildes standing),
    and a marker run longer than ~ (~~~2~~~) are issues.
    Strikethrough (~~old~~, paired or lone), approximations
    (~5, ~ 5), ranges (5~10), and home paths (~/bin,
    ~user) are left alone; frontmatter, fenced code,
    inline code, HTML comments and tags, URLs, and escaped
    tildes are skipped. Symlinks are never followed,
    caches excluded. Without -o nothing is written; -o
    FILE writes the text (or --json) report atomically and
    refuses to overwrite a scanned source file. Exit 1
    when a file cannot be read or PATH is bad; --strict
    also exits 1 when any issue exists, for CI.
    """
    report = build_subscripts(args.path)
    if args.output:
        destination = write_subscripts(report, args.output,
                                      as_json=args.json)
        summary = report.summary
        print(f"subscripts: {summary['spans']} span(s) in "
              f"{summary['files']} file(s), "
              f"{summary['single']} single, "
              f"{summary['longer']} longer, "
              f"{summary['empty']} empty, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_subscripts(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_kbd(args: argparse.Namespace) -> int:
    """Inventory Markdown <kbd> keyboard keys in PATH.

    Every kbd span in every Markdown file under PATH (a
    single Markdown file, one skill folder, or a library
    directory) is listed with its line range, column,
    opening tag as written, kind (plain or attributed),
    attributes, and text, and the spans are checked per
    file: an unbalanced tag (<kbd>Ctrl with no close, or a
    stray </kbd>), an empty span (<kbd></kbd>, <kbd> </kbd>),
    a span crossing a blank line, a <kbd> nested inside
    another <kbd> (one key per span), content over 32
    characters, and malformed tags (self-closing <kbd/>, a
    spaced < kbd>, ill-formed attributes, attributes on a
    closing tag, a tag that never ends with '>') are
    issues. Tag names are case-insensitive (<KBD> counts)
    and well-formed attributes (<kbd class="key">) are
    allowed and recorded; frontmatter, fenced code, inline
    code, HTML comments, other tags, URLs, and escaped
    tags are skipped. Symlinks are never followed, caches
    excluded. Without -o nothing is written; -o FILE
    writes the text (or --json) report atomically and
    refuses to overwrite a scanned source file. Exit 1
    when a file cannot be read or PATH is bad; --strict
    also exits 1 when any issue exists, for CI.
    """
    report = build_kbd(args.path)
    if args.output:
        destination = write_kbd(report, args.output,
                                as_json=args.json)
        summary = report.summary
        print(f"kbd: {summary['spans']} span(s) in "
              f"{summary['files']} file(s), "
              f"{summary['plain']} plain, "
              f"{summary['attributed']} attributed, "
              f"{summary['empty']} empty, "
              f"{summary['issues']} issue(s), "
              f"{summary['errors']} error(s) -> {destination}")
    elif args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_kbd(report), end="")
    if report.summary["errors"]:
        return 1
    return 1 if args.strict and report.any_issues else 0


def _cmd_frontmatter(args: argparse.Namespace) -> int:
    """View or edit one skill's SKILL.md frontmatter.

    PATH is a skill folder or its SKILL.md file. With no
    --set/--unset the parsed fields are shown in file order,
    with the frontmatter validation errors/warnings validate
    would report. --set KEY=VALUE (repeatable; VALUE written
    [a, b] is a list) and --unset KEY (repeatable) edit
    surgically: only the named fields' lines change, other
    fields, comments, and the body survive byte for byte, and
    the write is atomic. Known and custom fields are both
    allowed (custom fields warn, as in validate). The result
    is validated before writing — an edit that would leave
    the frontmatter invalid is refused, file untouched.
    Symlinks, a missing path, and unparseable frontmatter are
    refused. Exit 1 on refusal or when the viewed frontmatter
    has validation errors, 0 otherwise.
    """
    if args.set or args.unset:
        set_values: dict[str, str | list[str]] = {}
        for assignment in args.set:
            key, separator, raw = assignment.partition("=")
            if not separator:
                raise SkillpackError(
                    f"--set {assignment!r} is not KEY=VALUE — "
                    "e.g. --set author=Jane or "
                    "--set 'tags=[video, captions]'")
            key = key.strip()
            if key in set_values:
                raise SkillpackError(
                    f"field {key!r} is set twice — pass it once "
                    "with its final value")
            set_values[key] = parse_frontmatter_value(raw)
        report = edit_frontmatter(args.path, set_values,
                                  unset_keys=args.unset)
    else:
        report = read_frontmatter(args.path)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(render_frontmatter(report), end="")
    return 1 if report.errors else 0


def _cmd_remove(args: argparse.Namespace) -> int:
    """Remove installed skills and forget their lockfile entries.

    A name whose folder is already gone but whose lockfile entry
    remains is cleaned up too — otherwise `update` would resurrect a
    skill the user deleted by hand. --dry-run reports without
    deleting; exit code is non-zero if any name failed, but the rest
    are still processed.
    """
    target = args.target or str(default_skills_dir())
    lock = read_lock(target)
    rows = []
    failures = 0
    for name in args.names:
        row = {"name": name, "removed": False, "dry_run": bool(args.dry_run),
               "path": str(Path(target).expanduser() / name),
               "source": lock[name].source if name in lock else None,
               "error": None}
        try:
            try:
                remove_skill(name, target, dry_run=args.dry_run)
            except SkillpackError:
                if name not in lock or (Path(target).expanduser() / name).exists():
                    raise
                row["path"] = None  # folder already gone; lock entry only
            if not args.dry_run:
                forget_install(target, name)
            row["removed"] = True
        except SkillpackError as exc:
            failures += 1
            row["error"] = str(exc)
        rows.append(row)
        if not args.json:
            verb = "would remove" if args.dry_run else "removed"
            if row["error"]:
                print(f"FAIL  {name}: {row['error']}", file=sys.stderr)
            elif row["path"] is None:
                print(f"{verb}: {name} (lockfile entry only, folder already gone)")
            else:
                suffix = f" (was from {row['source']})" if row["source"] else ""
                print(f"{verb}: {name}{suffix}")
    if args.json:
        print(json.dumps(rows, indent=2))
    return 1 if failures else 0

def _cmd_prune(args: argparse.Namespace) -> int:
    """Remove unambiguous junk from the skills directory.

    `prune [DIR] [--dry-run] [--json]` (DIR defaults to the
    configured skills directory; --target DIR is the older spelling
    of the same thing). Orphan lockfile entries (folder gone —
    `update` would resurrect the skill), empty folders (including
    empty sub-folders inside a skill, and folders holding only
    caches), broken symlinks, and caches (`__pycache__`,
    `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.DS_Store`,
    `Thumbs.db`, stray `.pyc`/`.pyo`, including inside skill
    folders). Anything with real content is never touched, a valid
    skill folder is never deleted, and symlinks are never followed.
    --dry-run reports the same list and deletes nothing; --json
    emits {target, dry_run, count, total_bytes, summary, items}.
    Exit codes: 0 when the library is clean or everything found was
    pruned (a dry run that finds junk still exits 0 — it is a
    report, not a failure), 1 when the directory does not exist or
    an item cannot be deleted, 2 for a contradictory invocation
    (DIR and --target naming different directories).
    """
    if (args.directory and args.target
            and Path(args.directory).expanduser()
            != Path(args.target).expanduser()):
        print(f"error: prune got two different directories: "
              f"{args.directory} and --target {args.target} — "
              "pass one", file=sys.stderr)
        return 2
    target = args.directory or args.target or str(default_skills_dir())
    report = prune_library(target, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    if not report.items:
        print(f"nothing to prune in {target} — library is clean")
        return 0
    verb = "would prune" if args.dry_run else "pruned"
    for item in report.items:
        size = (f" ({_human_bytes(item.bytes)})" if item.bytes else "")
        print(f"{verb}: {item.name} ({item.kind}){size} — {item.detail}")
    reclaimed = (f" ({_human_bytes(report.total_bytes)} "
                 + ("would be reclaimed" if args.dry_run else "reclaimed")
                 + ")" if report.total_bytes else "")
    print(f"summary: {report.count} item(s) "
          + ("would be pruned" if args.dry_run else "pruned")
          + reclaimed)
    return 0


def _cmd_rename(args: argparse.Namespace) -> int:
    """Rename an installed skill: folder, frontmatter, lockfile entry.

    All three move together so the renamed skill still validates and
    `update` still finds its recorded source. --dry-run runs every
    check and reports without changing anything.
    """
    target = args.target or str(default_skills_dir())
    result = rename_skill(args.old, args.new, target, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
        return 0
    verb = "would rename" if args.dry_run else "renamed"
    suffix = f" (from {result.source})" if result.source else ""
    print(f"{verb}: {result.old_name} -> {result.new_name}{suffix}")
    return 0


def _human_bytes(total: int) -> str:
    size = float(total)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{total} B"  # unreachable; keeps type checkers honest


def _cmd_stats(args: argparse.Namespace) -> int:
    """Measure a skills directory: counts, sizes, sources, coverage.

    Read-only. Invalid folders are measured with their errors shown,
    and lockfile entries whose folder is gone are named as orphans.
    """
    directory = args.directory or str(default_skills_dir())
    stats = library_stats(directory, sort=args.sort)
    if args.json:
        print(json.dumps(stats.to_dict(), indent=2))
        return 0
    if not stats.skills and not stats.orphan_lock_entries:
        print(f"no skills found in {stats.directory}")
        return 0
    for skill in stats.skills:
        label = skill.name + (f" v{skill.version}" if skill.version else "")
        status = "OK  " if skill.ok else "FAIL"
        print(f"{status}  {label}  {_human_bytes(skill.bytes)}, "
              f"{skill.files} file(s), {skill.skill_md_words} word(s) "
              f"of instructions, from {skill.source or 'unrecorded'}")
        for error in skill.errors:
            print(f"      {error}")
    for name in stats.orphan_lock_entries:
        print(f"WARN  {name}: lockfile entry with no folder "
              "(clean up with: skillpack remove " + name + ")")
    summary = stats.summary
    sources = ", ".join(f"{count} {kind}" for kind, count
                        in sorted(summary["sources"].items()))
    print(f"stats: {summary['skills']} skill(s) "
          f"({summary['valid']} valid, {summary['invalid']} invalid), "
          f"{summary['files']} file(s), {_human_bytes(summary['bytes'])}, "
          f"{summary['skill_md_words']} word(s) of instructions in "
          f"{stats.directory}")
    print(f"  versioned {summary['with_version']}/{summary['skills']}, "
          f"authored {summary['with_author']}/{summary['skills']}, "
          f"recorded {summary['recorded']}/{summary['skills']}"
          + (f"; sources: {sources}" if sources else ""))
    if stats.largest is not None and len(stats.skills) > 1:
        print(f"  largest: {stats.largest.name} "
              f"({_human_bytes(stats.largest.bytes)}); "
              f"longest instructions: {stats.longest.name} "
              f"({stats.longest.skill_md_words} words)")
    return 0



def _cmd_tags(args: argparse.Namespace) -> int:
    """Count declared tags across the installed skills, read-only.

    Every distinct tag with the skills declaring it, most-used first
    (ties alphabetical), counted case-insensitively as validation
    de-duplicates — `Video` and `video` on different skills are one
    tag. Skills declaring no tags are named as untagged, and invalid
    folders are counted (their declared tags still count) with the
    invalid total in the summary. --json emits {directory, summary,
    tags, untagged} for tooling.
    """
    directory = args.directory or str(default_skills_dir())
    report = library_tags(directory)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    if not report.skills:
        print(f"no skills found in {report.directory}")
        return 0
    for entry in report.tags:
        print(f"{entry.tag}  {entry.count} skill(s): "
              + ", ".join(entry.skills))
    if report.untagged:
        print(f"untagged  {len(report.untagged)} skill(s): "
              + ", ".join(report.untagged))
    summary = report.summary
    print(f"tags: {summary['distinct_tags']} distinct tag(s) across "
          f"{summary['skills']} skill(s) ({summary['tagged']} tagged, "
          f"{summary['untagged']} untagged"
          + (f", {summary['invalid']} invalid" if summary['invalid'] else "")
          + f") in {report.directory}")
    return 0

def _cmd_show(args: argparse.Namespace) -> int:
    """Show one installed skill in detail, read-only.

    `list` names skills and `inspect` shows an archive; `show` is the
    close look at one installed skill: description, version/author/tags,
    recorded lockfile source (or "unrecorded"), validation status
    with errors/warnings, size, and SKILL.md lines/words. --files
    lists every file with its size (SKILL.md included, caches
    excluded as in `stats`); --body prints the SKILL.md body after
    the frontmatter (the whole file when the frontmatter does not
    parse). An invalid skill is still shown, errors attached, and
    exits 0 — only a name that is not an installed skill (path,
    symlink, missing, no SKILL.md) is an error.
    """
    target = args.target or str(default_skills_dir())
    detail = show_skill(args.name, target)
    if args.json:
        print(json.dumps(detail.to_dict(include_files=args.files,
                                        include_body=args.body), indent=2))
        return 0
    label = detail.name + (f" v{detail.version}" if detail.version else "")
    if detail.author:
        label += f" by {detail.author}"
    print(label)
    if detail.description:
        print(f"  {detail.description}")
    if detail.tags:
        print(f"  tags: {', '.join(detail.tags)}")
    print(f"  path: {detail.path}")
    if detail.recorded:
        suffix = (f" (installed v{detail.installed_version}"
                  if detail.installed_version else " (installed")
        if detail.installed_at:
            suffix += f" at {detail.installed_at}"
        print(f"  source: {detail.source}{suffix})")
        if detail.pinned:
            held = (f" at v{detail.pinned_version}"
                    if detail.pinned_version else "")
            since = f" since {detail.pinned_at}" if detail.pinned_at else ""
            print(f"  pinned: yes{held}{since} — update skips it "
                  f"(`skillpack unpin {detail.name}` to let it move, "
                  "or update --force)")
            if detail.pin_drifted:
                print(f"  pin drift: installed "
                      f"v{detail.installed_version} has moved off the "
                      f"pin at v{detail.pinned_version} "
                      f"(`skillpack pin {detail.name}` re-pins at "
                      f"v{detail.installed_version})")
    else:
        print("  source: unrecorded (no lockfile entry — "
              "reinstall to record it)")
    if detail.ok:
        status = "valid"
        if detail.warnings:
            status += f" ({len(detail.warnings)} warning(s))"
    else:
        status = "INVALID"
    print(f"  validation: {status}")
    for error in detail.errors:
        print(f"  error: {error}")
    for warning in detail.warnings:
        print(f"  warning: {warning}")
    print(f"  files: {detail.file_count} file(s) "
          f"({detail.supporting_files} supporting), "
          f"{detail.bytes} bytes ({_human_bytes(detail.bytes)}) total; "
          f"SKILL.md {detail.skill_md_lines} line(s), "
          f"{detail.skill_md_words} word(s)")
    if args.files:
        for file in detail.files:
            print(f"    {file.path}  ({file.bytes} bytes)")
    if args.body:
        print("  body:")
        print(detail.body, end="" if detail.body.endswith("\n") else "\n")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    args.directory = args.directory or str(default_skills_dir())
    report = doctor(args.directory)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        for result in report.skills:
            label = result.name or result.path.name
            if result.version:
                label += f" v{result.version}"
            status = "OK  " if result.ok else "FAIL"
            print(f"{status}  {label}")
        for issue in report.issues:
            tag = "FAIL" if issue.severity == "error" else "WARN"
            print(f"{tag}  {issue.where}: {issue.message}")
        summary = report.to_dict()["summary"]
        print(
            f"doctor: {summary['valid']}/{summary['skills']} skills valid, "
            f"{summary['errors']} error(s), {summary['warnings']} warning(s) "
            f"in {report.directory}"
        )
    return 0 if report.healthy(strict=args.strict) else 1


def _cmd_audit(args: argparse.Namespace) -> int:
    """One release gate for a whole library: validate + doctor + lint."""
    args.directory = args.directory or str(default_skills_dir())
    report = audit(args.directory)
    if args.json:
        print(json.dumps({**report.to_dict(),
                          "strict": bool(args.strict),
                          "passed": report.healthy(strict=args.strict)},
                         indent=2))
    else:
        for skill in report.skills:
            status = "OK  " if skill.healthy(strict=args.strict) else "FAIL"
            print(f"{status}  {skill.name} — {skill.errors} error(s), "
                  f"{skill.warnings} warning(s)")
            for issue in skill.lint.issues:
                label = ("FAIL" if issue.severity == "error" or args.strict
                         else "WARN")
                where = issue.where
                if issue.line:
                    where += f":{issue.line}"
                print(f"      {label}  {where}: {issue.message}")
        for issue in report.doctor.issues:
            tag = ("FAIL" if issue.severity == "error" or args.strict
                   else "WARN")
            print(f"{tag}  {issue.where}: {issue.message}")
        summary = report.to_dict()["summary"]
        print(
            f"audit: grade {report.grade} — {summary['valid']}/"
            f"{summary['skills']} skills valid, {summary['lint_clean']} "
            f"lint-clean, {summary['errors']} error(s), "
            f"{summary['warnings']} warning(s) in {report.directory}"
            + (" (strict)" if args.strict else ""))
    return 0 if report.healthy(strict=args.strict) else 1


def _cmd_graph(args: argparse.Namespace) -> int:
    """Show how the skills in a directory reference each other.

    A reference is a whole-token mention of a distinctive (hyphen,
    underscore, or digit) skill name in a SKILL.md body or a
    supporting .md file — plain mentions, backticks, and relative
    links all count — while a single-plain-word name (``studio``)
    counts only in backticks or as a relative link, never as bare
    prose. Self-references are ignored. The report lists each
    skill's outgoing references and referenced-by count, orphans
    (no references either way), hubs (most referenced), reference
    cycles, and broken references (markdown links to a sibling
    skill folder that does not exist). Exit code is 1 when a broken
    reference is found and 0 otherwise; cycles are listed but do
    not fail by default — skills cross-referencing each other is
    normal — unless --strict gates on them for CI. Invalid skills
    are shown with their errors but do not affect the exit code;
    that gate is `audit`.
    """
    args.directory = args.directory or str(default_skills_dir())
    report = skill_graph(args.directory)
    if args.json:
        print(json.dumps({**report.to_dict(),
                          "strict": bool(args.strict),
                          "passed": report.healthy(strict=args.strict)},
                         indent=2))
        return 0 if report.healthy(strict=args.strict) else 1
    if not report.skills:
        print(f"no skills found in {report.directory}")
        return 0
    for skill in report.skills:
        status = "OK  " if skill.valid else "FAIL"
        refs = ", ".join(skill.references) if skill.references else "-"
        print(f"{status}  {skill.name} -> {refs} "
              f"(referenced by {skill.incoming})")
        for error in skill.errors:
            print(f"      {error}")
    if report.hubs:
        hubs = ", ".join(f"{s.name} ({s.incoming})" for s in report.hubs)
        print(f"hubs: {hubs}")
    if report.orphans:
        print("orphans: " + ", ".join(s.name for s in report.orphans))
    for cycle in report.cycles:
        print("cycle: " + " -> ".join(cycle + cycle[:1]))
    for broken in report.broken_references:
        print(f"broken: {broken.source} links to missing skill "
              f"{broken.target!r} (in {', '.join(broken.files)})")
    summary = report.summary
    print(f"graph: {summary['skills']} skill(s), "
          f"{summary['edges']} reference(s), "
          f"{summary['orphans']} orphan(s), "
          f"{summary['cycles']} cycle(s), "
          f"{summary['broken_references']} broken reference(s) "
          f"in {report.directory}"
          + (" (strict)" if args.strict else ""))
    return 0 if report.healthy(strict=args.strict) else 1


def _cmd_lint(args: argparse.Namespace) -> int:
    """Lint skill content: links in supporting files, placeholders,
    description trigger, heading structure, orphan templates.
    Validation findings are included. --strict promotes warnings
    to failures; --json for tooling. Exit 0 only when all pass."""
    results = lint_skills(args.paths)
    all_ok = True
    rows = []
    for result in results:
        passed = result.healthy(strict=args.strict)
        all_ok = all_ok and passed
        rows.append({**result.to_dict(), "strict": bool(args.strict),
                     "passed": passed})
        if not args.json:
            for issue in result.issues:
                label = ("FAIL" if issue.severity == "error" or args.strict
                         else "WARN")
                where = issue.where
                if issue.line:
                    where += f":{issue.line}"
                print(f"{label}  {result.path}/{where}: {issue.message}")
            if passed:
                print(f"PASS  {result.name or result.path} — "
                      f"{len(result.warnings)} warning(s)")
    if args.json:
        print(json.dumps(rows, indent=2))
    elif len(rows) > 1:
        print(f"{sum(r['passed'] for r in rows)}/{len(rows)} skills "
              "lint-clean" + (" (strict)" if args.strict else ""))
    return 0 if all_ok else 1


def _cmd_pack(args: argparse.Namespace) -> int:
    archive = pack_skill(args.path, output=args.output)
    print(f"packed: {archive}")
    print(f"sha256: {archive_sha256(archive)}")
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    info = inspect_archive(args.archive)
    if args.json:
        print(json.dumps(info.to_dict(), indent=2))
        return 0
    label = info.name + (f" v{info.version}" if info.version else "")
    if info.author:
        label += f" by {info.author}"
    print(label)
    if info.description:
        print(f"  {info.description}")
    for name, size in info.files:
        print(f"  {name}  ({size} bytes)")
    print(f"  {len(info.files)} file(s), {info.total_size} bytes unpacked")
    print(f"  sha256: {info.sha256}")
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    """Compare two skills (folders or .skillpack.zip archives).

    Exit codes follow diff(1): 0 when identical, 1 when they differ,
    2 when the comparison could not be made (missing path, unsafe or
    malformed archive) — so scripts can tell "changed" from "broken".
    """
    try:
        result = diff_skills(args.left, args.right)
    except SkillpackError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
        return 0 if result.identical else 1
    if result.identical:
        print(f"identical: {result.left} and {result.right} "
              f"({len(result.unchanged)} file(s))")
        return 0
    print(f"diff: {result.left} -> {result.right}")
    if result.frontmatter_changes:
        print("frontmatter:")
        for change in result.frontmatter_changes:
            left = change.left if change.left is not None else "(none)"
            right = change.right if change.right is not None else "(none)"
            print(f"  {change.field}: {left} -> {right}")
    for label, error in (("left", result.left_frontmatter_error),
                         ("right", result.right_frontmatter_error)):
        if error:
            print(f"WARN  {label} SKILL.md frontmatter: {error}")
    for file in result.files:
        if file.status == "added":
            print(f"added: {file.path} ({file.right_size} bytes, "
                  f"sha256: {file.right_sha256})")
        elif file.status == "removed":
            print(f"removed: {file.path} ({file.left_size} bytes, "
                  f"sha256: {file.left_sha256})")
        elif file.binary:
            print(f"changed: {file.path} (binary, {file.left_size} -> "
                  f"{file.right_size} bytes, sha256: {file.left_sha256} "
                  f"-> {file.right_sha256})")
        else:
            print(f"changed: {file.path} ({file.left_size} -> "
                  f"{file.right_size} bytes)")
        if file.diff:
            print(file.diff)
    summary = result.to_dict()["summary"]
    print(f"summary: {summary['added']} added, {summary['removed']} "
          f"removed, {summary['changed']} changed, "
          f"{summary['unchanged']} unchanged")
    return 1


def _cmd_config(args: argparse.Namespace) -> int:
    config = (set_skills_dir(args.set_skills_dir)
              if args.set_skills_dir else load_config())
    if args.json:
        print(json.dumps(config.to_dict(), indent=2))
        return 0
    print(f"config file: {config.config_path}"
          + ("" if config.config_exists else " (does not exist yet)"))
    print(f"skills directory: {config.skills_dir} (from {config.skills_dir_source})")
    if config.skills_dir_source == "env":
        print("SKILLPACK_SKILLS_DIR is set and overrides the config file")
    print("install, update, pin, unpin, bump, outdated, show, tags, related, duplicates, coverage, catalog, index, rename, remove, doctor, audit, graph, "
          "list, export, and import use this directory when none is given")
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    query = " ".join(args.query)
    directory = args.directory or str(default_skills_dir())
    results = search(query, directory=directory, index=args.index,
                     limit=args.limit)
    if args.json:
        print(json.dumps([entry.to_dict() for entry in results], indent=2))
        return 0
    if not results:
        print(f"no skills matching {query!r} in {directory} or the "
              "registry index — try `skillpack find` to search GitHub")
        return 0
    for entry in results:
        label = entry.name + (f" v{entry.version}" if entry.version else "")
        if entry.installed:
            label += " (installed)"
        print(label)
        print(f"  {entry.description}")
        if entry.tags:
            print(f"  tags: {', '.join(entry.tags)}")
        if entry.install_hint:
            print(f"  {entry.install_hint}")
    return 0


def _cmd_registry_build(args: argparse.Namespace) -> int:
    entries = build_index(args.directory, source_prefix=args.source_prefix)
    output = write_index(entries, args.output or registry_path())
    print(f"indexed {len(entries)} skill(s) from {args.directory} -> {output}")
    print("search it with: skillpack search <words>")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    directory = args.directory or str(default_skills_dir())
    result = export_bundle(args.archive, directory)
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
        return 0
    for skipped in result.skipped:
        print(f"WARN  skipped invalid folder {skipped['name']}: "
              + "; ".join(skipped["errors"]), file=sys.stderr)
    print(f"exported {len(result.skills)} skill(s) from {directory} "
          f"-> {result.archive}")
    for skill in result.skills:
        label = skill.name + (f" v{skill.version}" if skill.version else "")
        print(f"  {label}" + (f" (from {skill.source})" if skill.source else ""))
    if result.lockfile_included:
        print("  lockfile entries included")
    print(f"sha256: {result.sha256}")
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    target = args.target or str(default_skills_dir())
    result = import_bundle(args.archive, target, force=args.force)
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
        return 0
    for skill, dest in zip(result.skills, result.installed):
        label = skill.name + (f" v{skill.version}" if skill.version else "")
        print(f"imported: {label} -> {dest}")
    if result.lockfile_restored:
        print("lockfile entries restored: "
              + ", ".join(result.lockfile_restored))
    return 0


def _cmd_freeze(args: argparse.Namespace) -> int:
    """Write the library recipe (name/source/version per skill).

    Without --output the freeze JSON goes to stdout so it can be
    piped or redirected; unrecorded folders are named on stderr
    because they have no recorded source to freeze. Exit code is 1
    when nothing could be frozen, so scripts notice an empty recipe.
    """
    target = args.target or str(default_skills_dir())
    report = freeze_library(target)
    for name in report.unrecorded:
        print(f"WARN  {name}: installed but unrecorded — reinstall it "
              "once to record its source, or use `skillpack export` "
              "for a full backup", file=sys.stderr)
    if args.output:
        destination = write_freeze(report, args.output, force=args.force)
        if args.json:
            payload = report.to_dict()
            payload["output"] = str(destination)
            payload["unrecorded"] = report.unrecorded
            print(json.dumps(payload, indent=2))
        else:
            print(f"froze {len(report.entries)} skill(s) from {target} "
                  f"-> {destination}")
            for entry in report.entries:
                label = entry.name + (f" v{entry.version}"
                                      if entry.version else "")
                print(f"  {label} (from {entry.source})")
            print(f"restore with: skillpack restore {destination}")
    else:
        print(json.dumps(report.to_dict(), indent=2))
    return 0 if report.entries else 1


def _cmd_restore(args: argparse.Namespace) -> int:
    """Re-install every skill in a freeze file from its recorded source.

    Every entry is attempted; already-installed skills are skipped
    unless --force, --dry-run previews without writing, and the
    exit code is 1 when any entry failed.
    """
    target = args.target or str(default_skills_dir())
    report = restore_freeze(args.file, target, dry_run=args.dry_run,
                            force=args.force)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 1 if report.failures else 0
    labels = {"installed": "INSTALLED", "ready": "READY",
              "skipped-exists": "SKIPPED", "failed": "FAILED"}
    for entry in report.entries:
        label = entry.name + (f" v{entry.version}" if entry.version else "")
        print(f"{labels[entry.status]:<9}  {label} — {entry.detail}")
    data = report.to_dict()
    verb = "ready" if args.dry_run else "installed"
    print(f"summary: {data['count']} skill(s), {data['installed']} {verb}, "
          f"{data['skipped']} skipped, {data['failed']} failed")
    if args.dry_run:
        print("dry run: nothing installed")
    return 1 if report.failures else 0


def _cmd_completion(args: argparse.Namespace) -> int:
    # Generated from a fresh parser so the script always matches this CLI,
    # including the completion subcommand itself.
    print(generate_completion(args.shell, build_parser()), end="")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="skillpack",
        description="Scaffold, validate, lint, list, show, find, search, preview, install, update, pin known-good versions against updates, bump skill versions, check for outdated skills, measure library stats, count declared tags, recommend related skills, find near-duplicate skills, measure completeness coverage, generate an HTML catalog, generate a Markdown index, generate a README for a skill or library, format SKILL.md frontmatter, view and edit one skill's frontmatter fields, generate a table of contents, render a paste-ready prompt, draw a skills tree, outline headings with section word counts, extract fenced code blocks, extract Markdown tables with defect checks, extract Markdown image references with alt-text and broken-local checks, inventory TODO/FIXME/XXX/HACK/NOTE markers, inventory Markdown blockquotes and check them for empty quotes, depth jumps, missing spaces, and alert defects, inventory Markdown emphasis and check it for unbalanced markers, empty emphasis, and spans crossing blank lines, inventory Markdown inline code and check it for unbalanced backticks, empty code spans, and spans crossing blank lines, inventory Markdown/HTML entities and check them for unknown names, malformed numeric/hex forms, missing semicolons, and bare ampersands, inventory Markdown strikethrough and check it for unbalanced markers, empty spans, spans crossing blank lines, spaced markers, overlong marker runs, and paired single tildes, inventory Markdown autolinks and check them for empty brackets, malformed angle forms, invalid email addresses, and bare URLs and email addresses, inventory Markdown math and check it for unbalanced delimiters, empty spans, inline spans crossing blank lines, spaces just inside inline delimiters, and overlong delimiter runs, inventory Markdown highlights and check them for unbalanced markers, empty spans, spans crossing blank lines, spaced markers, and overlong marker runs, leaving single equals signs alone, inventory Markdown superscripts and check them for unbalanced markers, empty spans, spans crossing blank lines, spaced markers, and overlong caret runs, leaving footnote labels, exponent notation, and unpaired spaced carets alone, inventory Markdown subscripts and check them for unbalanced markers, empty spans, spans crossing blank lines, spaced markers, and overlong tilde runs, leaving strikethrough, approximations, ranges, and home paths alone, inventory Markdown <kbd> keyboard keys and check them for unbalanced tags, empty spans, spans crossing blank lines, nested spans, overlong content, and malformed tags, find duplicate file contents by hash, inventory and check Markdown links, rename, remove, doctor, audit, graph skill references, pack, inspect, diff, export, import, configure, and "
        "freeze and restore a library recipe, and generate shell completions for reusable skills for AI assistants.",
    )
    parser.add_argument("--version", action="version", version=f"skillpack {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="scaffold a new skill folder")
    p_init.add_argument("path", help="folder to create, e.g. skills/my-skill")
    p_init.add_argument("--name", help="skill name (default: folder name)")
    p_init.add_argument(
        "--from", dest="from_skill", metavar="SKILL",
        help="scaffold by copying an existing skill folder "
             "(name rewritten, version reset to 0.1.0)")
    p_init.set_defaults(func=_cmd_init)

    p_validate = sub.add_parser("validate", help="validate a skill folder")
    p_validate.add_argument("paths", nargs="+", metavar="PATH",
                            help="skill folder(s) to check")
    p_validate.add_argument("--strict", action="store_true",
                            help="treat warnings as failures (for CI)")
    p_validate.add_argument("--json", action="store_true",
                            help="machine-readable JSON, one object per path")
    p_validate.set_defaults(func=_cmd_validate)

    p_list = sub.add_parser("list", help="list skills in a directory")
    p_list.add_argument("directory", nargs="?", help="directory containing skill folders (default: configured skills directory)")
    p_list.add_argument(
        "--json", action="store_true",
        help="machine-readable JSON, including recorded install source")
    p_list.set_defaults(func=_cmd_list)

    p_find = sub.add_parser("find", help="search GitHub for skill packs")
    p_find.add_argument("keyword", nargs="+", help="words to search for")
    p_find.add_argument(
        "--limit", type=int, default=10,
        help="maximum results, at least 1 (default: 10)",
    )
    p_find.add_argument(
        "--sort", choices=FIND_SORTS, default="stars",
        help="order results by stars, most recently updated, or "
             "GitHub best-match relevance (default: stars)",
    )
    p_find.add_argument(
        "--min-stars", type=int, default=0, metavar="N",
        help="only show repositories with at least N stars (default: 0)",
    )
    p_find.add_argument(
        "--json", action="store_true", help="machine-readable JSON report"
    )
    p_find.set_defaults(func=_cmd_find)

    p_install = sub.add_parser(
        "install",
        help="install a skill folder, .skillpack.zip archive, or github:owner/repo[/path]",
    )
    p_install.add_argument(
        "sources", metavar="SOURCE", nargs="+",
        help="one or more skill folders, .skillpack.zip archives, or "
             "github:owner/repo[/path][@ref] specs; a batch attempts "
             "every source and reports each result",
    )
    p_install.add_argument(
        "--target",
        help="skills directory to install into (default: configured "
             "skills directory, see `skillpack config`)",
    )
    p_install.add_argument(
        "--force", action="store_true", help="overwrite an existing skill"
    )
    p_install.add_argument(
        "--dry-run", action="store_true",
        help="preview the install (identity, validation, files, "
             "destination, conflicts) and install nothing",
    )
    p_install.add_argument(
        "--json", action="store_true",
        help="machine-readable JSON report of each source result",
    )
    p_install.set_defaults(func=_cmd_install)

    p_preview = sub.add_parser(
        "preview",
        help="preview installing a skill folder, archive, or "
             "github:owner/repo[/path] without installing anything",
    )
    p_preview.add_argument(
        "source",
        help="skill folder, .skillpack.zip archive, or github:owner/repo[/path][@ref]",
    )
    p_preview.add_argument(
        "--target",
        help="skills directory it would install into (default: "
             "configured skills directory, see `skillpack config`)",
    )
    p_preview.add_argument(
        "--files", action="store_true",
        help="list every file that would arrive, with its size",
    )
    p_preview.add_argument(
        "--json", action="store_true", help="machine-readable JSON report"
    )
    p_preview.set_defaults(func=_cmd_preview)

    p_update = sub.add_parser(
        "update",
        help="re-install skills from their recorded lockfile source "
             "(several names at once; --dry-run compares versions "
             "and writes nothing)",
    )
    p_update.add_argument(
        "names", nargs="*", metavar="NAME",
        help="skill(s) to update (default: every recorded skill; "
             "unrecorded installed skills are reported skipped)")
    p_update.add_argument(
        "--target",
        help="skills directory to update in (default: configured "
             "skills directory, see `skillpack config`)",
    )
    p_update.add_argument(
        "--dry-run", action="store_true",
        help="compare versions (recorded local source and registry, "
             "as `outdated` does; GitHub sources are not fetched) "
             "and report what would update, writing nothing",
    )
    p_update.add_argument(
        "--force", action="store_true",
        help="re-install even when the recorded source declares the "
             "installed version (or an older one), and update pinned "
             "skills too (the pin itself is kept)",
    )
    p_update.add_argument(
        "--index", metavar="FILE",
        help="registry index JSON to compare versions against "
             "(default: ~/.config/skillpack/registry.json if it "
             "exists)",
    )
    p_update.add_argument(
        "--json", action="store_true",
        help="machine-readable JSON report of each skill result",
    )
    p_update.set_defaults(func=_cmd_update)

    p_outdated = sub.add_parser(
        "outdated",
        help="report which installed skills have a newer version "
             "available, without updating anything")
    p_outdated.add_argument(
        "directory", nargs="?",
        help="skills directory to check (default: configured "
             "skills directory, see `skillpack config`)")
    p_outdated.add_argument(
        "--index", metavar="FILE",
        help="registry index JSON to check versions against (default: "
             "~/.config/skillpack/registry.json if it exists)")
    p_outdated.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_outdated.set_defaults(func=_cmd_outdated)

    p_verify = sub.add_parser(
        "verify",
        help="verify installed files against the hashes recorded at "
             "install time, or check .skillpack.zip archives, "
             "bundles, skill folders, and library directories by "
             "path before installing them")
    p_verify.add_argument(
        "paths", nargs="*", metavar="PATH_OR_NAME",
        help="skill name(s) in the target library (the original "
             "form), or path(s): .skillpack.zip archive, bundle, "
             "skill folder, or library directory; bare names may "
             "be mixed with paths (default: every recorded and "
             "installed skill in the target library)")
    p_verify.add_argument(
        "--target", metavar="DIR",
        help="skills directory bare names are looked up in "
             "(default: configured skills directory, see "
             "`skillpack config`); with explicit paths only, "
             "--target is a usage error")
    p_verify.add_argument(
        "--strict", action="store_true",
        help="warnings (unrecorded/no-baseline skills, cache junk "
             "inside an archive) also fail the check")
    p_verify.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_verify.set_defaults(func=_cmd_verify)

    p_pin = sub.add_parser(
        "pin",
        help="pin installed skills to their current version so "
             "`update` skips them (no names, or --list, lists pins)")
    p_pin.add_argument(
        "names", nargs="*", metavar="NAME",
        help="installed skill(s) to pin (omit to list pinned skills)")
    p_pin.add_argument(
        "--list", action="store_true",
        help="list pinned skills instead of pinning")
    p_pin.add_argument(
        "--target", metavar="DIR",
        help="skills directory to pin in (default: configured "
             "skills directory, see `skillpack config`)")
    p_pin.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_pin.set_defaults(func=_cmd_pin)

    p_unpin = sub.add_parser(
        "unpin",
        help="remove pins so `update` refreshes those skills again")
    p_unpin.add_argument(
        "names", nargs="+", metavar="NAME",
        help="pinned skill(s) to unpin")
    p_unpin.add_argument(
        "--target", metavar="DIR",
        help="skills directory to unpin in (default: configured "
             "skills directory, see `skillpack config`)")
    p_unpin.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_unpin.set_defaults(func=_cmd_unpin)

    p_bump = sub.add_parser(
        "bump",
        help="bump installed skills' versions (frontmatter and "
             "lockfile together): bump NAME... [major|minor|patch], "
             "default patch, or --set X.Y.Z for one skill")
    p_bump.add_argument(
        "names", nargs="+", metavar="NAME",
        help="installed skill(s) to bump; a trailing major, minor, "
             "or patch after the names picks the part to step "
             "(default: patch)")
    p_bump.add_argument(
        "--set", dest="set_version", metavar="X.Y.Z",
        help="set this exact version instead of stepping (one "
             "skill only; inserts the version line when the skill "
             "declares none)")
    p_bump.add_argument(
        "--target", metavar="DIR",
        help="skills directory to bump in (default: configured "
             "skills directory, see `skillpack config`)")
    p_bump.add_argument(
        "--dry-run", action="store_true",
        help="show the would-be versions without writing anything")
    p_bump.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_bump.set_defaults(func=_cmd_bump)

    p_stats = sub.add_parser(
        "stats",
        help="measure a skills directory: counts, sizes, instruction "
             "words, sources, and version/author coverage")
    p_stats.add_argument(
        "directory", nargs="?",
        help="skills directory to measure (default: configured "
             "skills directory, see `skillpack config`)")
    p_stats.add_argument(
        "--sort", choices=("name", "size", "words"), default="name",
        help="order skills by name, total size, or SKILL.md word "
             "count (default: name)")
    p_stats.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_stats.set_defaults(func=_cmd_stats)

    p_tags = sub.add_parser(
        "tags",
        help="count declared tags across installed skills: every tag "
             "with its skill count, most-used first, plus untagged "
             "skills")
    p_tags.add_argument(
        "directory", nargs="?",
        help="skills directory to census (default: configured "
             "skills directory, see `skillpack config`)")
    p_tags.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_tags.set_defaults(func=_cmd_tags)

    p_show = sub.add_parser(
        "show",
        help="show one installed skill in detail: description, "
             "recorded source, validation, size, and files")
    p_show.add_argument(
        "name", metavar="NAME", help="installed skill name to show")
    p_show.add_argument(
        "--target",
        help="skills directory to look in (default: configured "
             "skills directory, see `skillpack config`)")
    p_show.add_argument(
        "--files", action="store_true",
        help="list every file in the skill with its size "
             "(SKILL.md included, caches excluded)")
    p_show.add_argument(
        "--body", action="store_true",
        help="print the SKILL.md body after the frontmatter")
    p_show.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_show.set_defaults(func=_cmd_show)

    p_related = sub.add_parser(
        "related",
        help="recommend installed skills related to one skill, "
             "scored by shared tags, direct references, and "
             "shared description keywords, with reasons")
    p_related.add_argument(
        "name", metavar="NAME", help="installed skill name to relate to")
    p_related.add_argument(
        "--target", metavar="DIR",
        help="skills directory to look in (default: configured "
             "skills directory, see `skillpack config`)")
    p_related.add_argument(
        "--limit", type=int, default=DEFAULT_LIMIT, metavar="N",
        help=f"most recommendations to show (default: {DEFAULT_LIMIT})")
    p_related.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_related.set_defaults(func=_cmd_related)

    p_duplicates = sub.add_parser(
        "duplicates",
        help="find near-duplicate installed skills: identical "
             "SKILL.md bodies, or description/body token-set "
             "Jaccard similarity at or above --threshold "
             "(exit 1 when any pair is found)")
    p_duplicates.add_argument(
        "directory", nargs="?",
        help="skills directory to check (default: configured "
             "skills directory, see `skillpack config`)")
    p_duplicates.add_argument(
        "--threshold", type=float, default=DEFAULT_THRESHOLD,
        metavar="T",
        help="similarity at or above which two skills count as "
             f"near-duplicates, greater than 0 and at most 1 "
             f"(default: {DEFAULT_THRESHOLD})")
    p_duplicates.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_duplicates.set_defaults(func=_cmd_duplicates)

    p_coverage = sub.add_parser(
        "coverage",
        help="report what each installed skill is still missing "
             "(description, version, author, tags, template, "
             "example, supporting files, references) with a "
             "completeness score per skill")
    p_coverage.add_argument(
        "directory", nargs="?",
        help="skills directory to check (default: configured "
             "skills directory, see `skillpack config`)")
    p_coverage.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any skill is incomplete")
    p_coverage.add_argument(
        "--min", type=int, default=None, metavar="N",
        help="exit 1 when any skill scores below N percent "
             "(0-100)")
    p_coverage.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_coverage.set_defaults(func=_cmd_coverage)


    p_catalog = sub.add_parser(
        "catalog",
        help="render the library as one self-contained, searchable "
             "HTML catalog page (inline CSS/JS, no external assets)")
    p_catalog.add_argument(
        "directory", nargs="?",
        help="skills directory to catalog (default: configured "
             "skills directory, see `skillpack config`)")
    p_catalog.add_argument(
        "-o", "--output", metavar="FILE",
        help="catalog file to write (default: print HTML to stdout)")
    p_catalog.add_argument(
        "--title", metavar="TITLE",
        help="page title (default: Skill catalog)")
    p_catalog.set_defaults(func=_cmd_catalog)

    p_index = sub.add_parser(
        "index",
        help="render the library as a deterministic Markdown "
             "index table for a README (name, description, "
             "version, author, source, status)")
    p_index.add_argument(
        "directory", nargs="?", metavar="DIR",
        help="skills directory to index (default: configured "
             "skills directory, see `skillpack config`)")
    p_index.add_argument(
        "-o", "--output", metavar="FILE",
        help="index file to write (default: print to stdout, "
             "nothing written)")
    p_index.add_argument(
        "--title", metavar="TITLE",
        help="index heading (default: Skills)")
    p_index.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_index.set_defaults(func=_cmd_index)

    p_changelog = sub.add_parser(
        "changelog",
        help="render what changed between two library snapshots "
             "(skills directory, freeze file, or lockfile on each "
             "side) as Markdown: added, removed, changed")
    p_changelog.add_argument(
        "old", metavar="OLD",
        help="older snapshot: skills directory, freeze file, or "
             "lockfile")
    p_changelog.add_argument(
        "new", metavar="NEW",
        help="newer snapshot: skills directory, freeze file, or "
             "lockfile")
    p_changelog.add_argument(
        "-o", "--output", metavar="FILE",
        help="changelog file to write (default: print to stdout, "
             "nothing written)")
    p_changelog.add_argument(
        "--title", metavar="TITLE",
        help="changelog heading (default: Skill library changes)")
    p_changelog.add_argument(
        "--check", action="store_true",
        help="exit 1 when anything changed (for CI drift gates)")
    p_changelog.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_changelog.set_defaults(func=_cmd_changelog)

    p_readme = sub.add_parser(
        "readme",
        help="generate a README.md for a skill folder, or for "
             "every skill in a library directory, from its "
             "SKILL.md frontmatter and files")
    p_readme.add_argument(
        "path", metavar="PATH",
        help="skill folder (contains SKILL.md) or library "
             "directory of skill folders")
    p_readme.add_argument(
        "--write", action="store_true",
        help="write README.md into each skill folder (default: "
             "print to stdout, nothing written)")
    p_readme.add_argument(
        "--force", action="store_true",
        help="with --write, overwrite an existing README.md")
    p_readme.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_readme.set_defaults(func=_cmd_readme)

    p_fmt = sub.add_parser(
        "fmt",
        help="format SKILL.md frontmatter into the canonical "
             "shape for a skill folder or a library directory")
    p_fmt.add_argument(
        "path", metavar="PATH",
        help="skill folder (contains SKILL.md) or library "
             "directory of skill folders")
    p_fmt.add_argument(
        "--check", action="store_true",
        help="write nothing; exit 1 if any skill would change")
    p_fmt.add_argument(
        "--diff", action="store_true",
        help="like --check, and print a unified diff per "
             "changed skill")
    p_fmt.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_fmt.set_defaults(func=_cmd_fmt)

    p_toc = sub.add_parser(
        "toc",
        help="generate a Markdown table of contents from a skill's "
             "SKILL.md headings (or every skill in a library)")
    p_toc.add_argument(
        "path", metavar="PATH",
        help="skill folder (contains SKILL.md) or library "
             "directory of skill folders")
    p_toc.add_argument(
        "--write", action="store_true",
        help="insert/refresh the TOC between skillpack:toc markers "
             "in SKILL.md (default: print only, nothing written)")
    p_toc.add_argument(
        "--max-depth", type=int, default=DEFAULT_TOC_MAX_DEPTH,
        metavar="N",
        help="deepest heading level to list, 1-6 (default: "
             f"{DEFAULT_TOC_MAX_DEPTH}; the H1 title is not listed)")
    p_toc.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_toc.set_defaults(func=_cmd_toc)

    p_prompt = sub.add_parser(
        "prompt",
        help="render a skill (or every skill in a library) as one "
             "self-contained paste-ready prompt, supporting text "
             "files inlined")
    p_prompt.add_argument(
        "path", metavar="PATH",
        help="skill folder (contains SKILL.md) or library "
             "directory of skill folders")
    p_prompt.add_argument(
        "--no-files", action="store_true",
        help="list supporting files by name instead of inlining "
             "their contents")
    p_prompt.add_argument(
        "--max-file-bytes", type=int,
        default=DEFAULT_PROMPT_MAX_FILE_BYTES, metavar="N",
        help="largest supporting file to inline; bigger files are "
             "listed as omitted (default: "
             f"{DEFAULT_PROMPT_MAX_FILE_BYTES})")
    p_prompt.add_argument(
        "-o", "--output", metavar="FILE",
        help="prompt file to write (default: print to stdout, "
             "nothing written)")
    p_prompt.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_prompt.set_defaults(func=_cmd_prompt)

    p_tree = sub.add_parser(
        "tree",
        help="draw a skill folder or library as a visual tree, "
             "skills marked valid/invalid, supporting files nested")
    p_tree.add_argument(
        "path", nargs="?", default=".", metavar="PATH",
        help="skill folder (contains SKILL.md) or library "
             "directory of skill folders (default: current "
             "directory)")
    p_tree.add_argument(
        "--depth", type=int, default=None, metavar="N",
        help="deepest level below PATH to draw, at least 1 "
             "(default: unlimited; cut-off folders get a … line)")
    p_tree.add_argument(
        "--sizes", action="store_true",
        help="show file sizes and recursive folder totals "
             "(caches excluded, symlinks not followed)")
    p_tree.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_tree.set_defaults(func=_cmd_tree)

    p_links = sub.add_parser(
        "links",
        help="inventory and check every Markdown link in a file, "
             "skill, or library (relative, external, anchor-only, "
             "mailto, other schemes; broken targets reported, "
             "nothing fetched)")
    p_links.add_argument(
        "path", nargs="?", default=".", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders "
             "(default: current directory)")
    p_links.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any link issue exists (CI)")
    p_links.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_links.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_links.set_defaults(func=_cmd_links)

    p_outline = sub.add_parser(
        "outline",
        help="outline headings of a Markdown file, skill, or library "
             "as a tree with GitHub anchors and per-section word "
             "counts (own and including subsections)")
    p_outline.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_outline.add_argument(
        "--max-depth", type=int, default=DEFAULT_OUTLINE_MAX_DEPTH,
        metavar="N",
        help="deepest heading level to list, 1-6 (default: "
             f"{DEFAULT_OUTLINE_MAX_DEPTH}; deeper words still count "
             "in ancestor totals)")
    p_outline.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_outline.set_defaults(func=_cmd_outline)

    p_codeblocks = sub.add_parser(
        "codeblocks",
        help="extract fenced code blocks from a Markdown file, "
             "skill, or library, with source file, line range, "
             "language, and size for each block")
    p_codeblocks.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_codeblocks.add_argument(
        "--lang", metavar="LANG", default=None,
        help="only blocks in this language, case-insensitive "
             "(--lang '' for unlabeled blocks only)")
    p_codeblocks.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created)")
    p_codeblocks.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_codeblocks.set_defaults(func=_cmd_codeblocks)


    p_dupfiles = sub.add_parser(
        "dupfiles",
        help="find duplicate file contents in a skill or library "
             "by content hash, with copies, sizes, and wasted bytes")
    p_dupfiles.add_argument(
        "path", nargs="?", default=".", metavar="PATH",
        help="skill folder (contains SKILL.md) or library "
             "directory of skill folders (default: current "
             "directory)")
    p_dupfiles.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any duplicate group is found (CI)")
    p_dupfiles.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_dupfiles.set_defaults(func=_cmd_dupfiles)

    p_tables = sub.add_parser(
        "tables",
        help="extract Markdown tables from a Markdown file, "
             "skill, or library, with headers, alignments, rows, "
             "and defect issues (ragged rows, bad headers)")
    p_tables.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_tables.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any table has an issue (CI)")
    p_tables.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created)")
    p_tables.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_tables.set_defaults(func=_cmd_tables)

    p_images = sub.add_parser(
        "images",
        help="extract Markdown image references from a Markdown "
             "file, skill, or library, with alt text, local/remote "
             "classification, and defect issues (missing alt, "
             "broken local paths)")
    p_images.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_images.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any image has an issue (CI)")
    p_images.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created)")
    p_images.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_images.set_defaults(func=_cmd_images)

    p_todos = sub.add_parser(
        "todos",
        help="inventory TODO/FIXME/XXX/HACK/NOTE markers in a "
             "Markdown file, skill, or library, with file, line, "
             "owner, text, and context")
    p_todos.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_todos.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any TODO or FIXME marker is found (CI)")
    p_todos.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_todos.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_todos.set_defaults(func=_cmd_todos)

    p_anchors = sub.add_parser(
        "anchors",
        help="verify internal #anchor links in a Markdown file, "
             "skill, or library against actual headings (GitHub "
             "slug rules, duplicate headings reported)")
    p_anchors.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_anchors.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any anchor issue exists (CI)")
    p_anchors.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_anchors.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_anchors.set_defaults(func=_cmd_anchors)

    p_footnotes = sub.add_parser(
        "footnotes",
        help="inventory Markdown footnotes in a Markdown file, "
             "skill, or library and check every [^label] reference "
             "against its definition (undefined, unused, "
             "duplicate, and empty notes reported)")
    p_footnotes.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_footnotes.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any footnote issue exists (CI)")
    p_footnotes.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_footnotes.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_footnotes.set_defaults(func=_cmd_footnotes)

    p_headings = sub.add_parser(
        "headings",
        help="inventory Markdown headings in a Markdown file, "
             "skill, or library and check heading hierarchy "
             "(skipped levels, multiple h1s, and empty headings "
             "reported)")
    p_headings.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_headings.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any heading issue exists (CI)")
    p_headings.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_headings.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_headings.set_defaults(func=_cmd_headings)

    p_lists = sub.add_parser(
        "lists",
        help="inventory Markdown lists in a Markdown file, "
             "skill, or library and check list health "
             "(empty items, ordered numbering breaks, mixed "
             "bullet markers, and checkbox defects reported)")
    p_lists.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_lists.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any list issue exists (CI)")
    p_lists.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_lists.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_lists.set_defaults(func=_cmd_lists)

    p_blockquotes = sub.add_parser(
        "blockquotes",
        help="inventory Markdown blockquotes in a Markdown file, "
             "skill, or library and check quote health "
             "(empty quotes, nesting depth jumps, markers run "
             "into their text, and unknown or misplaced GitHub "
             "alert markers reported)")
    p_blockquotes.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_blockquotes.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any blockquote issue exists (CI)")
    p_blockquotes.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_blockquotes.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_blockquotes.set_defaults(func=_cmd_blockquotes)

    p_emphasis = sub.add_parser(
        "emphasis",
        help="inventory Markdown emphasis in a Markdown file, "
             "skill, or library and check span health "
             "(unbalanced markers, empty emphasis, and spans "
             "crossing blank lines reported)")
    p_emphasis.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_emphasis.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any emphasis issue exists (CI)")
    p_emphasis.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_emphasis.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_emphasis.set_defaults(func=_cmd_emphasis)

    p_inline_code = sub.add_parser(
        "inline-code",
        help="inventory Markdown inline code in a Markdown file, "
             "skill, or library and check span health "
             "(unbalanced backticks, empty code spans, and spans "
             "crossing blank lines reported)")
    p_inline_code.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_inline_code.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any inline-code issue exists (CI)")
    p_inline_code.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_inline_code.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_inline_code.set_defaults(func=_cmd_inline_code)

    p_entities = sub.add_parser(
        "entities",
        help="inventory Markdown/HTML entities in a Markdown "
             "file, skill, or library and check entity health "
             "(unknown names, malformed numeric/hex forms, "
             "missing semicolons, and bare ampersands reported)")
    p_entities.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_entities.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any entity issue exists (CI)")
    p_entities.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_entities.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_entities.set_defaults(func=_cmd_entities)

    p_strikethrough = sub.add_parser(
        "strikethrough",
        help="inventory Markdown strikethrough in a Markdown "
             "file, skill, or library and check span health "
             "(unbalanced markers, empty spans, spans "
             "crossing blank lines, spaced markers, overlong "
             "marker runs, and paired single tildes reported)")
    p_strikethrough.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_strikethrough.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any strikethrough issue exists (CI)")
    p_strikethrough.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_strikethrough.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_strikethrough.set_defaults(func=_cmd_strikethrough)

    p_autolinks = sub.add_parser(
        "autolinks",
        help="inventory Markdown autolinks in a Markdown "
             "file, skill, or library and check their "
             "health (empty brackets, malformed angle "
             "forms, invalid email addresses, and bare "
             "URLs and email addresses reported)")
    p_autolinks.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_autolinks.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any autolink issue exists (CI)")
    p_autolinks.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_autolinks.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_autolinks.set_defaults(func=_cmd_autolinks)

    p_math = sub.add_parser(
        "math",
        help="inventory Markdown math in a Markdown "
             "file, skill, or library and check its "
             "health (unbalanced delimiters, empty spans, "
             "inline spans crossing blank lines, spaces "
             "just inside inline delimiters, and overlong "
             "delimiter runs reported; plain currency "
             "amounts left alone)")
    p_math.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_math.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any math issue exists (CI)")
    p_math.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_math.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_math.set_defaults(func=_cmd_math)

    p_highlights = sub.add_parser(
        "highlights",
        help="inventory Markdown highlights in a Markdown "
             "file, skill, or library and check their "
             "health (unbalanced markers, empty spans, "
             "spans crossing blank lines, spaced markers, "
             "and overlong marker runs reported; single "
             "equals signs left alone)")
    p_highlights.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_highlights.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any highlight issue exists (CI)")
    p_highlights.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_highlights.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_highlights.set_defaults(func=_cmd_highlights)

    p_superscripts = sub.add_parser(
        "superscripts",
        help="inventory Markdown superscripts in a Markdown "
             "file, skill, or library and check their "
             "health (unbalanced markers, empty spans, "
             "spans crossing blank lines, spaced markers, "
             "and overlong caret runs reported; footnote "
             "labels and exponent notation left alone)")
    p_superscripts.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_superscripts.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any superscript issue exists (CI)")
    p_superscripts.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_superscripts.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_superscripts.set_defaults(func=_cmd_superscripts)

    p_subscripts = sub.add_parser(
        "subscripts",
        help="inventory Markdown subscripts in a Markdown "
             "file, skill, or library and check their "
             "health (unbalanced markers, empty spans, "
             "spans crossing blank lines, spaced markers, "
             "and overlong tilde runs reported; "
             "strikethrough, approximations, ranges, and "
             "home paths left alone)")
    p_subscripts.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_subscripts.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any subscript issue exists (CI)")
    p_subscripts.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_subscripts.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_subscripts.set_defaults(func=_cmd_subscripts)

    p_kbd = sub.add_parser(
        "kbd",
        help="inventory Markdown <kbd> keyboard keys in a "
             "Markdown file, skill, or library and check "
             "their health (unbalanced tags, empty spans, "
             "spans crossing blank lines, nested spans, "
             "overlong content, and malformed tags "
             "reported; case-insensitive tag names and "
             "well-formed attributes allowed)")
    p_kbd.add_argument(
        "path", metavar="PATH",
        help="single Markdown file, skill folder (contains "
             "SKILL.md), or library directory of skill folders")
    p_kbd.add_argument(
        "--strict", action="store_true",
        help="exit 1 when any kbd issue exists (CI)")
    p_kbd.add_argument(
        "-o", "--output", metavar="FILE",
        help="write the report to FILE atomically instead of "
             "stdout (parent folders are created; a scanned "
             "source file is refused)")
    p_kbd.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_kbd.set_defaults(func=_cmd_kbd)

    p_frontmatter = sub.add_parser(
        "frontmatter",
        help="view one skill's SKILL.md frontmatter fields, or "
             "edit them with --set/--unset (validated before "
             "writing, body preserved byte for byte)")
    p_frontmatter.add_argument(
        "path", metavar="PATH",
        help="skill folder (contains SKILL.md) or its SKILL.md file")
    p_frontmatter.add_argument(
        "--set", action="append", default=[], metavar="KEY=VALUE",
        help="set a frontmatter field (repeatable); VALUE "
             "written [a, b] is a list, e.g. "
             "--set 'tags=[video, captions]'")
    p_frontmatter.add_argument(
        "--unset", action="append", default=[], metavar="KEY",
        help="remove a frontmatter field (repeatable)")
    p_frontmatter.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_frontmatter.set_defaults(func=_cmd_frontmatter)

    p_remove = sub.add_parser(
        "remove",
        help="remove installed skills and their lockfile entries")
    p_remove.add_argument(
        "names", nargs="+", metavar="NAME",
        help="installed skill name(s) to remove")
    p_remove.add_argument(
        "--target",
        help="skills directory to remove from (default: configured "
             "skills directory, see `skillpack config`)")
    p_remove.add_argument(
        "--dry-run", action="store_true",
        help="show what would be removed without deleting anything")
    p_remove.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_remove.set_defaults(func=_cmd_remove)


    p_prune = sub.add_parser(
        "prune",
        help="remove junk from the skills directory: orphan lockfile "
             "entries, empty folders, broken symlinks, caches "
             "(exit 0 clean/pruned, 1 missing directory or delete "
             "failure, 2 contradictory directories)")
    p_prune.add_argument(
        "directory", nargs="?", metavar="DIR",
        help="skills directory to prune (default: configured "
             "skills directory, see `skillpack config`)")
    p_prune.add_argument(
        "--target", metavar="DIR",
        help="same as the DIR argument (older spelling)")
    p_prune.add_argument(
        "--dry-run", action="store_true",
        help="show what would be pruned without deleting anything")
    p_prune.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_prune.set_defaults(func=_cmd_prune)
    p_rename = sub.add_parser(
        "rename",
        help="rename an installed skill (folder, SKILL.md name, and "
             "lockfile entry together)")
    p_rename.add_argument(
        "old", metavar="OLD", help="installed skill name to rename")
    p_rename.add_argument(
        "new", metavar="NEW",
        help="new name (lowercase letters, digits, single hyphens)")
    p_rename.add_argument(
        "--target",
        help="skills directory to rename in (default: configured "
             "skills directory, see `skillpack config`)")
    p_rename.add_argument(
        "--dry-run", action="store_true",
        help="show what would be renamed without changing anything")
    p_rename.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_rename.set_defaults(func=_cmd_rename)

    p_doctor = sub.add_parser(
        "doctor", help="health-check a whole skills directory"
    )
    p_doctor.add_argument(
        "directory",
        nargs="?",
        help="skills directory to check (default: configured "
             "skills directory, see `skillpack config`)",
    )
    p_doctor.add_argument(
        "--json", action="store_true", help="machine-readable JSON report"
    )
    p_doctor.add_argument(
        "--strict", action="store_true",
        help="exit non-zero on warnings too (for CI)",
    )
    p_doctor.set_defaults(func=_cmd_doctor)

    p_lint = sub.add_parser(
        "lint",
        help="lint skill content: supporting-file links, placeholders, "
             "description trigger, headings, orphan templates")
    p_lint.add_argument("paths", nargs="+", metavar="PATH",
                        help="skill folder(s) to lint")
    p_lint.add_argument("--strict", action="store_true",
                        help="treat warnings as failures (for CI)")
    p_lint.add_argument("--json", action="store_true",
                        help="machine-readable JSON, one object per path")
    p_lint.set_defaults(func=_cmd_lint)

    p_audit = sub.add_parser(
        "audit",
        help="one release gate for a whole skills directory: "
             "validate + doctor + lint, with a library grade")
    p_audit.add_argument(
        "directory", nargs="?",
        help="skills directory to audit (default: configured "
             "skills directory, see `skillpack config`)")
    p_audit.add_argument("--strict", action="store_true",
                         help="treat warnings as failures (for CI)")
    p_audit.add_argument("--json", action="store_true",
                         help="machine-readable JSON report")
    p_audit.set_defaults(func=_cmd_audit)

    p_graph = sub.add_parser(
        "graph",
        help="show how skills reference each other: outgoing and "
             "referenced-by counts, orphans, hubs, cycles, and "
             "broken links to missing sibling skills "
             "(exit 1 on a broken reference; --strict also "
             "fails on cycles)")
    p_graph.add_argument(
        "directory", nargs="?",
        help="skills directory to graph (default: configured "
             "skills directory, see `skillpack config`)")
    p_graph.add_argument("--strict", action="store_true",
                         help="exit non-zero on reference cycles too "
                              "(for CI)")
    p_graph.add_argument("--json", action="store_true",
                         help="machine-readable JSON report")
    p_graph.set_defaults(func=_cmd_graph)

    p_pack = sub.add_parser("pack", help="zip a skill folder into an archive")
    p_pack.add_argument("path", help="skill folder to pack")
    p_pack.add_argument(
        "-o", "--output", help="archive path (default: <name>.skillpack.zip)"
    )
    p_pack.set_defaults(func=_cmd_pack)

    p_inspect = sub.add_parser(
        "inspect", help="show what a .skillpack.zip contains, without installing")
    p_inspect.add_argument("archive", help=".skillpack.zip archive to inspect")
    p_inspect.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_inspect.set_defaults(func=_cmd_inspect)


    p_diff = sub.add_parser(
        "diff",
        help="compare two skills (folders or .skillpack.zip archives) "
             "file by file")
    p_diff.add_argument(
        "left", help="skill folder or .skillpack.zip archive")
    p_diff.add_argument(
        "right", help="skill folder or .skillpack.zip archive to "
                      "compare against")
    p_diff.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_diff.set_defaults(func=_cmd_diff)

    p_config = sub.add_parser(
        "config", help="show or set the default skills directory")
    p_config.add_argument(
        "--set-skills-dir", metavar="PATH",
        help="write skills_dir to the config file; install, update, "
             "outdated, doctor, and list then use it by default")
    p_config.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_config.set_defaults(func=_cmd_config)

    p_search = sub.add_parser(
        "search",
        help="search installed skills and the local registry index")
    p_search.add_argument("query", nargs="+", help="words to search for")
    p_search.add_argument(
        "--directory",
        help="skills directory to include as installed (default: "
             "configured skills directory)")
    p_search.add_argument(
        "--index", metavar="FILE",
        help="registry index JSON to search (default: "
             "~/.config/skillpack/registry.json if it exists)")
    p_search.add_argument(
        "--limit", type=int, default=20,
        help="maximum results (default: 20)")
    p_search.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_search.set_defaults(func=_cmd_search)

    p_registry = sub.add_parser(
        "registry", help="build a local registry index for `search`")
    registry_sub = p_registry.add_subparsers(
        dest="registry_command", required=True)
    p_registry_build = registry_sub.add_parser(
        "build", help="index every skill in a directory")
    p_registry_build.add_argument(
        "directory", help="directory containing skill folders")
    p_registry_build.add_argument(
        "-o", "--output", metavar="FILE",
        help="index file to write (default: "
             "~/.config/skillpack/registry.json)")
    p_registry_build.add_argument(
        "--source-prefix", metavar="PREFIX",
        help="record sources as PREFIX/<folder>, e.g. "
             "github:owner/repo/skills, so others can install from "
             "the index")
    p_registry_build.set_defaults(func=_cmd_registry_build)

    p_export = sub.add_parser(
        "export",
        help="back up a whole skills directory as one deterministic zip")
    p_export.add_argument("archive", help="bundle zip to write (must not exist)")
    p_export.add_argument(
        "--directory",
        help="skills directory to export (default: configured "
             "skills directory, see `skillpack config`)")
    p_export.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_export.set_defaults(func=_cmd_export)

    p_import = sub.add_parser(
        "import",
        help="restore a bundle made by `skillpack export`")
    p_import.add_argument("archive", help="bundle zip to import")
    p_import.add_argument(
        "--target",
        help="skills directory to import into (default: configured "
             "skills directory, see `skillpack config`)")
    p_import.add_argument(
        "--force", action="store_true",
        help="overwrite skills that are already installed")
    p_import.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_import.set_defaults(func=_cmd_import)

    p_freeze = sub.add_parser(
        "freeze",
        help="write a recipe (name/source/version) for a skills directory")
    p_freeze.add_argument(
        "--target",
        help="skills directory to freeze (default: configured "
             "skills directory, see `skillpack config`)")
    p_freeze.add_argument(
        "--output", "-o", metavar="FILE",
        help="freeze file to write (default: print JSON to stdout)")
    p_freeze.add_argument(
        "--force", action="store_true",
        help="overwrite the output file if it already exists")
    p_freeze.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_freeze.set_defaults(func=_cmd_freeze)

    p_restore = sub.add_parser(
        "restore",
        help="re-install every skill in a freeze file from its source")
    p_restore.add_argument("file", help="freeze file made by `skillpack freeze`")
    p_restore.add_argument(
        "--target",
        help="skills directory to restore into (default: configured "
             "skills directory, see `skillpack config`)")
    p_restore.add_argument(
        "--dry-run", action="store_true",
        help="preview every entry without installing anything")
    p_restore.add_argument(
        "--force", action="store_true",
        help="overwrite skills that are already installed")
    p_restore.add_argument(
        "--json", action="store_true", help="machine-readable JSON report")
    p_restore.set_defaults(func=_cmd_restore)

    p_completion = sub.add_parser(
        "completion", help="print a shell completion script")
    p_completion.add_argument(
        "shell", choices=SUPPORTED_SHELLS,
        help="shell to generate completions for")
    p_completion.set_defaults(func=_cmd_completion)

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
