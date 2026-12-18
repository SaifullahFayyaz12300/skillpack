"""Tests for batch install: ``skillpack install SOURCE...``.

A batch attempts every source in order, reports each result, and
exits 1 if any source failed — one bad source never blocks the rest.
--json covers real installs as well as dry runs.
"""

import json

from skillpack.cli import main
from skillpack.lockfile import read_lock
from skillpack.pack import pack_skill


def test_batch_installs_all_sources(make_skill, tmp_path, capsys):
    a = make_skill("alpha")
    b = make_skill("beta")
    target = tmp_path / "skills"
    code = main(["install", str(a), str(b), "--target", str(target)])
    assert code == 0
    out = capsys.readouterr().out
    assert f"installed: {target / 'alpha'}" in out
    assert f"installed: {target / 'beta'}" in out
    assert "2/2 installed" in out
    lock = read_lock(target)
    assert set(lock) == {"alpha", "beta"}


def test_batch_failure_does_not_stop_rest(make_skill, tmp_path, capsys):
    a = make_skill("alpha")
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "SKILL.md").write_text("no frontmatter\n", encoding="utf-8")
    b = make_skill("beta")
    target = tmp_path / "skills"
    code = main(["install", str(a), str(bad), str(b),
                 "--target", str(target)])
    assert code == 1
    captured = capsys.readouterr()
    assert "1/3 installed" not in captured.out
    assert "2/3 installed" in captured.out
    assert "error:" in captured.err
    assert (target / "alpha").is_dir()
    assert (target / "beta").is_dir()
    assert not (target / "bad").exists()


def test_batch_missing_source_reported(make_skill, tmp_path, capsys):
    a = make_skill("alpha")
    target = tmp_path / "skills"
    code = main(["install", str(tmp_path / "nope"), str(a),
                 "--target", str(target), "--json"])
    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 2
    assert payload["installed"] == 1
    assert payload["results"][0]["ok"] is False
    assert payload["results"][0]["error"]
    assert payload["results"][1]["ok"] is True
    assert payload["results"][1]["name"] == "alpha"
    assert payload["results"][1]["destination"] == str(target / "alpha")
    assert payload["results"][1]["recorded_source"] == str(a.resolve())


def test_single_install_json_plain_object(make_skill, tmp_path, capsys):
    a = make_skill("alpha")
    target = tmp_path / "skills"
    code = main(["install", str(a), "--target", str(target), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["name"] == "alpha"
    assert "results" not in payload


def test_single_install_json_failure(make_skill, tmp_path, capsys):
    a = make_skill("alpha")
    target = tmp_path / "skills"
    assert main(["install", str(a), "--target", str(target)]) == 0
    capsys.readouterr()
    code = main(["install", str(a), "--target", str(target), "--json"])
    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"]


def test_repeated_skill_in_batch_needs_force(make_skill, tmp_path, capsys):
    a = make_skill("alpha")
    target = tmp_path / "skills"
    code = main(["install", str(a), str(a), "--target", str(target)])
    assert code == 1
    assert "1/2 installed" in capsys.readouterr().out
    code = main(["install", str(a), str(a), "--target", str(target),
                 "--force"])
    assert code == 0
    assert "2/2 installed" in capsys.readouterr().out


def test_batch_mixes_folder_and_archive(make_skill, tmp_path, capsys):
    a = make_skill("alpha")
    b = make_skill("beta")
    archive = pack_skill(b, tmp_path / "beta.skillpack.zip")
    target = tmp_path / "skills"
    code = main(["install", str(a), str(archive),
                 "--target", str(target), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["installed"] == 2
    assert [r["name"] for r in payload["results"]] == ["alpha", "beta"]


def test_batch_dry_run_json_installs_nothing(make_skill, tmp_path, capsys):
    a = make_skill("alpha")
    b = make_skill("beta")
    target = tmp_path / "skills"
    code = main(["install", str(a), str(b), "--target", str(target),
                 "--dry-run", "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 2
    assert payload["ready"] == 2
    assert all(r["status"] == "ready" for r in payload["results"])
    assert not target.exists()


def test_batch_dry_run_blocked_and_missing(make_skill, tmp_path, capsys):
    a = make_skill("alpha")
    target = tmp_path / "skills"
    assert main(["install", str(a), "--target", str(target)]) == 0
    capsys.readouterr()
    code = main(["install", str(a), str(tmp_path / "nope"),
                 "--target", str(target), "--dry-run", "--json"])
    assert code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ready"] == 0
    assert payload["results"][0]["status"] == "blocked-exists"
    assert payload["results"][1]["status"] == "error"
    assert payload["results"][1]["error"]


def test_batch_dry_run_human_summary(make_skill, tmp_path, capsys):
    a = make_skill("alpha")
    b = make_skill("beta")
    target = tmp_path / "skills"
    code = main(["install", str(a), str(b), "--target", str(target),
                 "--dry-run"])
    assert code == 0
    out = capsys.readouterr().out
    assert "dry run: nothing installed" in out
    assert "2/2 ready to install" in out
    assert not target.exists()
