"""Tests for batch update: ``skillpack update [NAME...]``.

Every requested (or, bare, every recorded) skill is attempted in
order and reported with a per-skill verdict — updated, up-to-date,
skipped-no-source, failed, or in a dry run would-update/would-check
— plus a summary; exit code is 1 only when a skill failed. A dry run
writes nothing and never fetches a GitHub source.
"""

import json
import shutil

import pytest

import skillpack.update as update_module
from skillpack import update_skills
from skillpack.cli import main
from skillpack.lockfile import LOCK_FILENAME, read_lock, record_install
from skillpack.pack import pack_skill


@pytest.fixture(autouse=True)
def no_default_registry(tmp_path, monkeypatch):
    """Keep version comparison off the developer's real registry."""
    monkeypatch.setenv("SKILLPACK_REGISTRY",
                       str(tmp_path / "no-such-registry.json"))


def write_versioned(folder, version=None, body="# Demo\n\nDo the thing.\n"):
    folder.mkdir(parents=True, exist_ok=True)
    version_line = f"version: {version}\n" if version else ""
    (folder / "SKILL.md").write_text(
        f"---\nname: {folder.name}\n"
        "description: A useful demo skill for testing purposes.\n"
        f"{version_line}---\n\n{body}",
        encoding="utf-8")
    return folder


def install(tmp_path, name, version="1.0.0", target=None, body=None):
    """Install a versioned source skill; return (source, target)."""
    source = write_versioned(tmp_path / "src" / name, version,
                             **({"body": body} if body else {}))
    target = target or (tmp_path / "installed")
    assert main(["install", str(source), "--target", str(target)]) == 0
    return source, target


def snapshot(root):
    """{relative path: bytes} for everything under root."""
    return {str(p.relative_to(root)): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_multiple_names_update_in_order_with_summary(tmp_path, capsys):
    alpha_src, target = install(tmp_path, "alpha")
    beta_src, _ = install(tmp_path, "beta", target=target)
    write_versioned(alpha_src, "1.1.0", body="# Alpha\n\nNewer.\n")
    write_versioned(beta_src, "2.0.0", body="# Beta\n\nNewer.\n")
    capsys.readouterr()
    code = main(["update", "beta", "alpha", "--target", str(target)])
    assert code == 0
    out = capsys.readouterr().out
    assert out.index("updated: beta") < out.index("updated: alpha")
    assert "updated: alpha v1.0.0 -> v1.1.0" in out
    assert "summary: 2 updated, 0 up-to-date" in out
    assert "0 failed" in out
    assert "Newer" in (target / "alpha" / "SKILL.md").read_text()
    assert read_lock(target)["beta"].version == "2.0.0"


def test_bare_update_reports_unrecorded_as_skipped(tmp_path, capsys):
    _src, target = install(tmp_path, "alpha")
    write_versioned(target / "orphan", "3.0.0")  # installed, unrecorded
    capsys.readouterr()
    # alpha's source still declares 1.0.0, so it is up-to-date;
    # orphan has no source at all. Neither fails the run.
    assert main(["update", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "up-to-date: alpha v1.0.0" in out
    assert "skipped: orphan v3.0.0" in out
    assert "1 skipped (no source)" in out
    assert "0 failed" in out


def test_named_unrecorded_skill_is_skipped_not_failed(tmp_path, capsys):
    target = tmp_path / "installed"
    write_versioned(target / "orphan", "1.0.0")
    before = snapshot(target)
    code = main(["update", "orphan", "--target", str(target), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    [result] = payload["results"]
    assert result["status"] == "skipped-no-source"
    assert result["ok"] is True
    assert result["source"] is None
    assert payload["summary"]["skipped-no-source"] == 1
    assert snapshot(target) == before


def test_unknown_name_fails_but_rest_still_update(tmp_path, capsys):
    source, target = install(tmp_path, "alpha")
    write_versioned(source, "1.1.0")
    capsys.readouterr()
    code = main(["update", "nope", "alpha", "--target", str(target)])
    assert code == 1
    captured = capsys.readouterr()
    assert "FAIL  nope:" in captured.err
    assert "not in the lockfile" in captured.err
    assert "updated: alpha" in captured.out
    assert "1 updated" in captured.out and "1 failed" in captured.out
    assert read_lock(target)["alpha"].version == "1.1.0"


def test_deleted_source_fails_but_rest_still_update(tmp_path, capsys):
    alpha_src, target = install(tmp_path, "alpha")
    beta_src, _ = install(tmp_path, "beta", target=target)
    shutil.rmtree(alpha_src)
    write_versioned(beta_src, "1.1.0")
    capsys.readouterr()
    code = main(["update", "alpha", "beta", "--target", str(target),
                 "--json"])
    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    by_name = {r["name"]: r for r in payload["results"]}
    assert by_name["alpha"]["status"] == "failed"
    assert "no longer exists" in by_name["alpha"]["error"]
    assert by_name["beta"]["status"] == "updated"
    assert payload["summary"]["failed"] == 1


def test_equal_version_is_up_to_date_until_force(tmp_path, capsys):
    source, target = install(tmp_path, "alpha", body="# Alpha\n\nOld.\n")
    # Content changed, version did not: up-to-date, not re-installed.
    write_versioned(source, "1.0.0", body="# Alpha\n\nChanged.\n")
    capsys.readouterr()
    assert main(["update", "alpha", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "up-to-date: alpha v1.0.0" in out
    assert "Old" in (target / "alpha" / "SKILL.md").read_text()
    # --force is the escape hatch: blind reinstall, as before.
    assert main(["update", "alpha", "--target", str(target),
                 "--force"]) == 0
    assert "updated: alpha v1.0.0" in capsys.readouterr().out
    assert "Changed" in (target / "alpha" / "SKILL.md").read_text()


def test_older_source_never_silently_downgrades(tmp_path, capsys):
    source, target = install(tmp_path, "alpha", version="2.0.0")
    write_versioned(source, "1.0.0", body="# Alpha\n\nRollback.\n")
    capsys.readouterr()
    assert main(["update", "alpha", "--target", str(target),
                 "--json"]) == 0
    [result] = json.loads(capsys.readouterr().out)["results"]
    assert result["status"] == "up-to-date"
    assert "newer than source" in result["detail"]
    assert "Rollback" not in (target / "alpha" / "SKILL.md").read_text()
    assert main(["update", "alpha", "--target", str(target),
                 "--force"]) == 0
    capsys.readouterr()
    assert "Rollback" in (target / "alpha" / "SKILL.md").read_text()


def test_versionless_source_still_reinstalls(tmp_path, capsys):
    source, target = install(tmp_path, "alpha", version=None,
                             body="# Alpha\n\nOld.\n")
    write_versioned(source, None, body="# Alpha\n\nNew.\n")
    capsys.readouterr()
    assert main(["update", "alpha", "--target", str(target)]) == 0
    assert "updated: alpha" in capsys.readouterr().out
    assert "New" in (target / "alpha" / "SKILL.md").read_text()


def test_missing_installed_folder_is_reinstalled(tmp_path, capsys):
    _source, target = install(tmp_path, "alpha")
    shutil.rmtree(target / "alpha")
    capsys.readouterr()
    # Same version at the source, but the folder is gone: reinstall.
    assert main(["update", "alpha", "--target", str(target)]) == 0
    assert "updated: alpha" in capsys.readouterr().out
    assert (target / "alpha" / "SKILL.md").is_file()


def test_source_renamed_skill_is_refused(tmp_path, capsys):
    source, target = install(tmp_path, "alpha")
    beta_src, _ = install(tmp_path, "beta", target=target)
    # The recorded source folder now declares a different skill.
    text = (source / "SKILL.md").read_text().replace(
        "name: alpha", "name: gamma")
    (source / "SKILL.md").write_text(text, encoding="utf-8")
    write_versioned(beta_src, "1.1.0")
    before = snapshot(target)
    capsys.readouterr()
    code = main(["update", "alpha", "beta", "--target", str(target),
                 "--json"])
    assert code == 1
    by_name = {r["name"]: r
               for r in json.loads(capsys.readouterr().out)["results"]}
    assert by_name["alpha"]["status"] == "failed"
    assert "invalid skill" in by_name["alpha"]["error"]
    assert "does not match folder name" in by_name["alpha"]["error"]
    assert by_name["beta"]["status"] == "updated"
    # alpha's installed copy and lock entry are untouched; no gamma.
    after = snapshot(target)
    assert after["alpha/SKILL.md"] == before["alpha/SKILL.md"]
    assert not (target / "gamma").exists()
    assert "gamma" not in read_lock(target)


def test_duplicate_names_attempted_once(tmp_path, capsys):
    source, target = install(tmp_path, "alpha")
    write_versioned(source, "1.1.0")
    capsys.readouterr()
    assert main(["update", "alpha", "alpha", "--target", str(target),
                 "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 1
    assert payload["summary"]["updated"] == 1


def test_json_report_shape(tmp_path, capsys):
    source, target = install(tmp_path, "alpha")
    write_versioned(source, "1.2.0")
    capsys.readouterr()
    assert main(["update", "alpha", "--target", str(target),
                 "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["target"] == str(target)
    assert payload["dry_run"] is False
    assert payload["force"] is False
    assert payload["count"] == 1
    assert payload["summary"]["total"] == 1
    [result] = payload["results"]
    assert result["name"] == "alpha"
    assert result["status"] == "updated"
    assert result["ok"] is True
    assert result["previous_version"] == "1.0.0"
    assert result["version"] == "1.2.0"
    assert result["available_version"] == "1.2.0"
    assert result["checked_via"] == "source"
    assert result["source"] == str(source.resolve())
    assert result["destination"] == str(target / "alpha")
    assert result["error"] is None


def test_dry_run_would_update_and_writes_nothing(tmp_path, capsys):
    source, target = install(tmp_path, "alpha")
    write_versioned(source, "1.1.0", body="# Alpha\n\nNewer.\n")
    before = snapshot(target)
    lock_before = (target / LOCK_FILENAME).read_bytes()
    capsys.readouterr()
    code = main(["update", "--target", str(target), "--dry-run"])
    assert code == 0
    out = capsys.readouterr().out
    assert "would update: alpha v1.0.0 -> v1.1.0" in out
    assert "dry run: nothing updated" in out
    assert "1 would update" in out
    assert snapshot(target) == before
    assert (target / LOCK_FILENAME).read_bytes() == lock_before


def test_dry_run_up_to_date_and_versionless(tmp_path, capsys):
    _alpha_src, target = install(tmp_path, "alpha")
    beta_src, _ = install(tmp_path, "beta", version=None, target=target)
    write_versioned(beta_src, None, body="# Beta\n\nChanged.\n")
    before = snapshot(target)
    capsys.readouterr()
    assert main(["update", "--target", str(target), "--dry-run",
                 "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is True
    by_name = {r["name"]: r for r in payload["results"]}
    assert by_name["alpha"]["status"] == "up-to-date"
    assert by_name["beta"]["status"] == "would-update"
    assert "no comparable version" in by_name["beta"]["detail"]
    assert snapshot(target) == before


def test_dry_run_missing_or_invalid_source_fails(tmp_path, capsys):
    alpha_src, target = install(tmp_path, "alpha")
    beta_src, _ = install(tmp_path, "beta", target=target)
    shutil.rmtree(alpha_src)
    (beta_src / "SKILL.md").write_text("no frontmatter\n",
                                       encoding="utf-8")
    before = snapshot(target)
    capsys.readouterr()
    code = main(["update", "--target", str(target), "--dry-run",
                 "--json"])
    assert code == 1
    by_name = {r["name"]: r
               for r in json.loads(capsys.readouterr().out)["results"]}
    assert by_name["alpha"]["status"] == "failed"
    assert "no longer exists" in by_name["alpha"]["error"]
    assert by_name["beta"]["status"] == "failed"
    assert "invalid skill" in by_name["beta"]["error"]
    assert snapshot(target) == before


def test_dry_run_force_would_update_equal_version(tmp_path, capsys):
    _source, target = install(tmp_path, "alpha")
    before = snapshot(target)
    capsys.readouterr()
    assert main(["update", "alpha", "--target", str(target),
                 "--dry-run", "--force", "--json"]) == 0
    [result] = json.loads(capsys.readouterr().out)["results"]
    assert result["status"] == "would-update"
    assert "--force" in result["detail"]
    assert snapshot(target) == before


def _github_install(tmp_path, name="alpha", version="1.0.0"):
    """An installed skill recorded as coming from GitHub."""
    target = tmp_path / "installed"
    write_versioned(target / name, version)
    record_install(target, name, f"github:alice/pack/skills/{name}",
                   version=version)
    return target


def test_dry_run_github_would_check_without_fetching(tmp_path, capsys,
                                                     monkeypatch):
    target = _github_install(tmp_path)

    def forbidden(*args, **kwargs):
        raise AssertionError("dry run must not fetch GitHub")

    monkeypatch.setattr(update_module, "install_from_github", forbidden)
    before = snapshot(target)
    capsys.readouterr()
    code = main(["update", "alpha", "--target", str(target), "--dry-run"])
    assert code == 0
    out = capsys.readouterr().out
    assert "would check: alpha v1.0.0" in out
    assert "not fetched in a dry run" in out
    assert "1 would check" in out
    assert snapshot(target) == before


def test_dry_run_github_registry_newer_would_update(tmp_path, capsys):
    target = _github_install(tmp_path)
    index = tmp_path / "registry.json"
    index.write_text(json.dumps([{
        "name": "alpha", "description": "A useful demo skill.",
        "source": "github:alice/pack/skills/alpha", "version": "2.0.0",
    }]), encoding="utf-8")
    before = snapshot(target)
    capsys.readouterr()
    code = main(["update", "alpha", "--target", str(target), "--dry-run",
                 "--index", str(index), "--json"])
    assert code == 0
    [result] = json.loads(capsys.readouterr().out)["results"]
    assert result["status"] == "would-update"
    assert result["available_version"] == "2.0.0"
    assert result["checked_via"] == "registry"
    assert snapshot(target) == before


def test_dry_run_github_registry_equal_still_would_check(tmp_path, capsys):
    # A matching registry entry can lag the repository; it does not
    # prove the GitHub source is up-to-date.
    target = _github_install(tmp_path)
    index = tmp_path / "registry.json"
    index.write_text(json.dumps([{
        "name": "alpha", "description": "A useful demo skill.",
        "source": "github:alice/pack/skills/alpha", "version": "1.0.0",
    }]), encoding="utf-8")
    capsys.readouterr()
    assert main(["update", "alpha", "--target", str(target), "--dry-run",
                 "--index", str(index), "--json"]) == 0
    [result] = json.loads(capsys.readouterr().out)["results"]
    assert result["status"] == "would-check"
    assert "does not prove" in result["detail"]


def test_real_github_update_fetches_and_reports(tmp_path, capsys,
                                                monkeypatch):
    target = _github_install(tmp_path)

    def fake_install(spec, dest_dir, force=False):
        assert spec == "github:alice/pack/skills/alpha"
        assert force is True
        folder = write_versioned(
            tmp_path / "fetched" / "alpha", "2.0.0")
        dest = dest_dir / "alpha"
        shutil.copytree(folder, dest)
        return dest

    monkeypatch.setattr(update_module, "install_from_github", fake_install)
    capsys.readouterr()
    assert main(["update", "alpha", "--target", str(target)]) == 0
    out = capsys.readouterr().out
    assert "updated: alpha v1.0.0 -> v2.0.0" in out
    assert read_lock(target)["alpha"].version == "2.0.0"
    assert read_lock(target)["alpha"].source == \
        "github:alice/pack/skills/alpha"


def test_archive_source_update_and_dry_run(tmp_path, capsys):
    source = write_versioned(tmp_path / "src" / "alpha", "1.0.0")
    archive = pack_skill(source, tmp_path / "alpha.skillpack.zip")
    target = tmp_path / "installed"
    assert main(["install", str(archive), "--target", str(target)]) == 0
    capsys.readouterr()
    # Same archive version: up-to-date in both modes.
    assert main(["update", "alpha", "--target", str(target),
                 "--dry-run", "--json"]) == 0
    [result] = json.loads(capsys.readouterr().out)["results"]
    assert result["status"] == "up-to-date"
    # Repack a newer version over the same archive path.
    write_versioned(source, "1.1.0", body="# Alpha\n\nNewer.\n")
    archive.unlink()
    pack_skill(source, archive)
    assert main(["update", "alpha", "--target", str(target),
                 "--dry-run", "--json"]) == 0
    [result] = json.loads(capsys.readouterr().out)["results"]
    assert result["status"] == "would-update"
    assert result["available_version"] == "1.1.0"
    assert main(["update", "alpha", "--target", str(target)]) == 0
    assert "updated: alpha v1.0.0 -> v1.1.0" in capsys.readouterr().out
    assert "Newer" in (target / "alpha" / "SKILL.md").read_text()


def test_empty_directory_bare_and_named(tmp_path, capsys):
    target = tmp_path / "nothing-here"
    assert main(["update", "--target", str(target)]) == 1
    assert "no installs recorded" in capsys.readouterr().err
    assert main(["update", "--target", str(target), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 0
    assert "no installs recorded" in payload["error"]
    assert not target.exists()  # dry or not, nothing was created
    assert main(["update", "nope", "--target", str(target),
                 "--dry-run", "--json"]) == 1
    [result] = json.loads(capsys.readouterr().out)["results"]
    assert result["status"] == "failed"
    assert "not in the lockfile (recorded: none)" in result["error"]
    assert not target.exists()


def test_library_api_report(tmp_path):
    source, target = install(tmp_path, "alpha")
    write_versioned(source, "1.1.0")
    report = update_skills(["alpha", "nope"], target, dry_run=True)
    assert report.dry_run is True
    assert report.failed == 1
    assert report.summary["would-update"] == 1
    assert report.summary["total"] == 2
    payload = report.to_dict()
    assert payload["results"][0]["status"] == "would-update"
    assert payload["results"][1]["status"] == "failed"
    # The dry run changed nothing; a real run through the API does.
    assert read_lock(target)["alpha"].version == "1.0.0"
    report = update_skills(target=target)
    assert [r.status for r in report.results] == ["updated"]
    assert read_lock(target)["alpha"].version == "1.1.0"


def test_renamed_skill_updates_under_its_new_name(tmp_path, capsys):
    source, target = install(tmp_path, "alpha")
    assert main(["rename", "alpha", "beta",
                 "--target", str(target)]) == 0
    write_versioned(source, "1.1.0", body="# Alpha\n\nNewer.\n")
    capsys.readouterr()
    assert main(["update", "beta", "--target", str(target),
                 "--json"]) == 0
    [result] = json.loads(capsys.readouterr().out)["results"]
    assert result["status"] == "updated"
    assert "source declares 'alpha'" in result["detail"]
    # Updated in place under the recorded name; alpha not resurrected.
    assert not (target / "alpha").exists()
    text = (target / "beta" / "SKILL.md").read_text()
    assert "name: beta" in text and "Newer" in text
    lock = read_lock(target)
    assert list(lock) == ["beta"]
    assert lock["beta"].version == "1.1.0"
    assert lock["beta"].source == str(source.resolve())
