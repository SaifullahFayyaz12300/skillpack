"""Tests for ``skillpack verify PATH...`` path/archive/bundle checks (0.36.0).

The original ``verify [NAME...] [--target DIR]`` library form keeps
working (test_verify.py); these cover the path form: archives and
bundles checked before installing, skill folders against their
parent lockfile, library directories, bare names mixed with paths,
``--strict`` promoting warnings, and exit codes 0/1/2.
"""

import json
import stat
import warnings
import zipfile

import pytest
from conftest import write_skill

from skillpack import verify_paths
from skillpack.bundle import export_bundle
from skillpack.cli import main
from skillpack.pack import pack_skill


def make_archive(tmp_path, name="demo", extra=None):
    source = write_skill(tmp_path / "src" / name)
    if extra:
        (source / extra).write_text("supporting\n", encoding="utf-8")
    archive = pack_skill(source, tmp_path / f"{name}.skillpack.zip")
    return source, archive


def rewrite_zip(source, dest, transform):
    """Copy a zip, letting *transform* edit the {arcname: bytes} dict."""
    with zipfile.ZipFile(source) as zf:
        entries = {info.filename: zf.read(info.filename)
                   for info in zf.infolist() if not info.is_dir()}
    transform(entries)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for arcname in sorted(entries):
            zf.writestr(arcname, entries[arcname])
    return dest


def install_library(tmp_path, names=("demo",)):
    target = tmp_path / "installed"
    for name in names:
        source = write_skill(tmp_path / "src" / name)
        (source / "notes.md").write_text("supporting\n", encoding="utf-8")
        assert main(["install", str(source),
                     "--target", str(target)]) == 0
    return target


# --- single-skill archives -------------------------------------------------

def test_verify_archive_ok(tmp_path, capsys):
    _, archive = make_archive(tmp_path, extra="notes.md")
    report = verify_paths([archive])
    result = report.results[0]
    assert report.ok and result.status == "ok"
    assert result.kind == "archive" and result.name == "demo"
    assert result.file_count == 2 and len(result.sha256) == 64
    assert main(["verify", str(archive)]) == 0
    out = capsys.readouterr().out
    assert "OK" in out and "archive demo" in out and "sha256:" in out


def test_verify_archive_json(tmp_path, capsys):
    _, archive = make_archive(tmp_path)
    assert main(["verify", str(archive), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True and data["strict"] is False
    assert data["summary"] == {"total": 1, "ok": 1, "warning": 0,
                               "problem": 0, "problems": 0, "warnings": 0}
    assert data["results"][0]["kind"] == "archive"


def test_verify_archive_crc_corruption_named(tmp_path):
    payload = b"UNIQUE-PAYLOAD-" * 8
    archive = tmp_path / "demo.skillpack.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("demo/SKILL.md",
                    "---\nname: demo\ndescription: A useful demo "
                    "skill for testing purposes.\n---\n\n" + payload.decode())
    raw = bytearray(archive.read_bytes())
    at = raw.index(payload)
    raw[at] ^= 0xFF  # corrupt stored data; CRC no longer matches
    archive.write_bytes(bytes(raw))
    report = verify_paths([archive])
    assert not report.ok
    assert any("CRC" in p for p in report.results[0].problems)
    assert main(["verify", str(archive)]) == 1


def test_verify_not_a_zip_and_truncated(tmp_path):
    fake = tmp_path / "fake.skillpack.zip"
    fake.write_bytes(b"this is not a zip at all")
    report = verify_paths([fake])
    assert report.results[0].status == "problem"
    assert any("not a readable zip" in p
               for p in report.results[0].problems)
    _, archive = make_archive(tmp_path)
    truncated = tmp_path / "cut.skillpack.zip"
    truncated.write_bytes(archive.read_bytes()[:20])
    assert verify_paths([truncated]).results[0].status == "problem"


def test_verify_archive_unsafe_duplicate_and_symlink(tmp_path):
    archive = tmp_path / "evil.skillpack.zip"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("../escape.txt", "x")
            zf.writestr("/abs.txt", "x")
            zf.writestr("demo\\win.txt", "x")
            zf.writestr("demo/SKILL.md",
                        "---\nname: demo\ndescription: A useful demo "
                        "skill for testing purposes.\n---\n")
            zf.writestr("demo/SKILL.md", "duplicate")
            link = zipfile.ZipInfo("demo/link.md")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(link, "/etc/passwd")
    problems = verify_paths([archive]).results[0].problems
    joined = "\n".join(problems)
    assert "unsafe path" in joined and "../escape.txt" in joined
    assert "duplicate entry" in joined
    assert "symlink" in joined


def test_verify_archive_shape_problems(tmp_path):
    _, archive = make_archive(tmp_path)

    def add_top(entries):
        entries["stray.txt"] = b"stray"
        entries["other/SKILL.md"] = entries["demo/SKILL.md"]
    bad = rewrite_zip(archive, tmp_path / "bad.skillpack.zip", add_top)
    problems = verify_paths([bad]).results[0].problems
    assert any("top-level file" in p for p in problems)
    assert any("exactly one top-level" in p for p in problems)

    def drop_skill_md(entries):
        del entries["demo/SKILL.md"]
        entries["demo/notes.md"] = b"notes"
    bad2 = rewrite_zip(archive, tmp_path / "bad2.skillpack.zip",
                       drop_skill_md)
    assert any("has no demo/SKILL.md" in p
               for p in verify_paths([bad2]).results[0].problems)


def test_verify_archive_name_mismatch(tmp_path):
    _, archive = make_archive(tmp_path)

    def rename(entries):
        entries["demo/SKILL.md"] = entries["demo/SKILL.md"].replace(
            b"name: demo", b"name: other")
    bad = rewrite_zip(archive, tmp_path / "bad.skillpack.zip", rename)
    problems = verify_paths([bad]).results[0].problems
    assert any("does not match archive folder" in p for p in problems)


def test_verify_archive_junk_warns_and_strict_fails(tmp_path, capsys):
    _, archive = make_archive(tmp_path)

    def add_junk(entries):
        entries["demo/__pycache__/x.pyc"] = b"bytecode"
    junky = rewrite_zip(archive, tmp_path / "junky.skillpack.zip",
                        add_junk)
    report = verify_paths([junky])
    assert report.ok and report.results[0].status == "warning"
    assert main(["verify", str(junky)]) == 0
    capsys.readouterr()
    assert main(["verify", str(junky), "--strict"]) == 1
    assert "warning:" in capsys.readouterr().out


# --- bundles ----------------------------------------------------------------

def make_bundle(tmp_path, capsys, names=("demo", "helper")):
    target = install_library(tmp_path, names)
    capsys.readouterr()
    bundle = tmp_path / "library.zip"
    export_bundle(bundle, target)
    return target, bundle


def test_verify_bundle_ok(tmp_path, capsys):
    _, bundle = make_bundle(tmp_path, capsys)
    report = verify_paths([bundle])
    result = report.results[0]
    assert report.ok and result.kind == "bundle"
    assert [e.status for e in result.entries] == ["ok", "ok"]
    assert main(["verify", str(bundle), "--strict"]) == 0


def test_verify_bundle_hash_drift_named(tmp_path, capsys):
    _, bundle = make_bundle(tmp_path, capsys)

    def tamper(entries):
        entries["demo/notes.md"] = b"tampered\n"
        del entries["helper/notes.md"]
        entries["demo/extra.txt"] = b"dropped in\n"
    bad = rewrite_zip(bundle, tmp_path / "bad-bundle.zip", tamper)
    report = verify_paths([bad])
    assert not report.ok
    by_name = {e.name: e for e in report.results[0].entries}
    assert by_name["demo"].status == "modified"
    assert by_name["demo"].changed == ["notes.md"]
    assert by_name["demo"].added == ["extra.txt"]
    assert by_name["helper"].removed == ["notes.md"]
    assert main(["verify", str(bad)]) == 1


def test_verify_bundle_manifest_mismatch(tmp_path, capsys):
    _, bundle = make_bundle(tmp_path, capsys)

    def add_folder(entries):
        entries["sneaky/SKILL.md"] = (
            b"---\nname: sneaky\ndescription: A useful demo skill "
            b"for testing purposes.\n---\n")
    bad = rewrite_zip(bundle, tmp_path / "bad-bundle.zip", add_folder)
    problems = verify_paths([bad]).results[0].problems
    assert any("not listed in the manifest" in p for p in problems)

    def drop_folder(entries):
        for key in [k for k in entries if k.startswith("helper/")]:
            del entries[key]
    bad2 = rewrite_zip(bundle, tmp_path / "bad2-bundle.zip", drop_folder)
    problems2 = verify_paths([bad2]).results[0].problems
    assert any("no helper/ folder" in p for p in problems2)


def test_verify_bundle_without_lockfile_warns(tmp_path, capsys):
    target = tmp_path / "handmade"
    write_skill(target / "demo")
    bundle = tmp_path / "library.zip"
    export_bundle(bundle, target)
    report = verify_paths([bundle])
    assert report.ok and report.results[0].status == "warning"
    assert any("no lockfile" in w for w in report.results[0].warnings)
    assert not verify_paths([bundle], strict=True).ok
    assert main(["verify", str(bundle), "--strict"]) == 1


def test_verify_bundle_version_mismatch(tmp_path, capsys):
    _, bundle = make_bundle(tmp_path, capsys)

    def bump_manifest(entries):
        manifest = json.loads(entries["skillpack-bundle.json"])
        manifest["skills"][0]["version"] = "9.9.9"
        entries["skillpack-bundle.json"] = json.dumps(manifest).encode()
        name = manifest["skills"][0]["name"]
        entries[f"{name}/SKILL.md"] = entries[
            f"{name}/SKILL.md"].replace(
                b"description:", b"version: 1.0.0\ndescription:")
    bad = rewrite_zip(bundle, tmp_path / "bad-bundle.zip", bump_manifest)
    problems = verify_paths([bad]).results[0].problems
    assert any("manifest records 9.9.9" in p for p in problems)


# --- folders, libraries, names, misc paths ----------------------------------

def test_verify_skill_folder_unrecorded_and_strict(tmp_path, capsys):
    folder = write_skill(tmp_path / "demo")
    report = verify_paths([folder])
    result = report.results[0]
    assert result.kind == "skill" and result.status == "warning"
    assert result.entries[0].status == "unrecorded"
    assert main(["verify", str(folder)]) == 0
    capsys.readouterr()
    assert main(["verify", str(folder), "--strict"]) == 1


def test_verify_skill_folder_against_parent_lockfile(tmp_path, capsys):
    target = install_library(tmp_path)
    capsys.readouterr()
    folder = target / "demo"
    assert verify_paths([folder], strict=True).ok
    (folder / "notes.md").write_text("hand edit\n", encoding="utf-8")
    report = verify_paths([folder])
    assert not report.ok
    assert any("changed: notes.md" in p
               for p in report.results[0].problems)


def test_verify_library_directory_path(tmp_path, capsys):
    target = install_library(tmp_path, ("demo", "helper"))
    capsys.readouterr()
    report = verify_paths([target], strict=True)
    assert report.ok and report.results[0].kind == "library"
    assert report.summary["total"] == 1
    (target / "helper" / "SKILL.md").write_text("broken\n")
    assert main(["verify", str(target)]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "helper" in out


def test_verify_empty_library_warns(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    report = verify_paths([empty])
    assert report.results[0].status == "warning"
    assert not verify_paths([empty], strict=True).ok


def test_verify_mixed_paths_and_bare_name(tmp_path, capsys):
    target = install_library(tmp_path)
    _, archive = make_archive(tmp_path / "elsewhere")
    capsys.readouterr()
    assert main(["verify", str(archive), "demo",
                 "--target", str(target), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [r["kind"] for r in data["results"]] == ["archive", "name"]
    # Unknown bare name mixed with a path is a problem, not a crash,
    # and does not stop the rest of the batch.
    assert main(["verify", "nope", str(archive),
                 "--target", str(target)]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "archive demo" in out


def test_verify_missing_and_plain_file_paths(tmp_path):
    report = verify_paths([tmp_path / "nope.skillpack.zip",
                           tmp_path / "no/such/dir"])
    assert [r.kind for r in report.results] == ["missing", "missing"]
    assert not report.ok
    plain = tmp_path / "notes.txt"
    plain.write_text("hello\n", encoding="utf-8")
    result = verify_paths([plain]).results[0]
    assert result.kind == "file" and result.status == "problem"
    assert main(["verify", str(plain)]) == 1


def test_verify_target_without_bare_name_is_usage_error(tmp_path, capsys):
    _, archive = make_archive(tmp_path)
    assert main(["verify", str(archive),
                 "--target", str(tmp_path)]) == 2
    assert "--target only applies" in capsys.readouterr().err


def test_verify_duplicates_checked_once(tmp_path):
    _, archive = make_archive(tmp_path)
    report = verify_paths([archive, str(archive), archive])
    # Path and its string form are the same argument once stringified.
    assert report.summary["total"] == 1


def test_verify_legacy_strict_promotes_unrecorded(tmp_path, capsys):
    target = install_library(tmp_path)
    write_skill(target / "handmade")
    capsys.readouterr()
    assert main(["verify", "--target", str(target)]) == 0
    capsys.readouterr()
    assert main(["verify", "--target", str(target), "--strict"]) == 1
    capsys.readouterr()
    assert main(["verify", "--target", str(target),
                 "--strict", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["strict"] is True and data["ok"] is False
    assert data["summary"]["unrecorded"] == 1


def test_verify_symlinked_skill_folder_refused(tmp_path):
    folder = write_skill(tmp_path / "real" / "demo")
    link = tmp_path / "demo"
    try:
        link.symlink_to(folder, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    result = verify_paths([link]).results[0]
    assert result.status == "problem"
    assert any("symlink" in p for p in result.problems)
