import argparse

import pytest

from skillpack import SUPPORTED_SHELLS, __version__, generate_completion
from skillpack.cli import build_parser, main
from skillpack.completion import collect_commands

EXPECTED_COMMANDS = [
    "init", "validate", "list", "show", "find", "install", "update", "rename", "bump", "duplicates",
    "doctor", "audit", "graph", "pack", "inspect", "config", "completion",
]

KEY_OPTIONS = [
    "--json", "--from", "--set-skills-dir", "--force",
    "--strict", "--limit", "--target", "--output", "--version", "--dry-run", "--set", "--threshold",
]


@pytest.mark.parametrize("shell", SUPPORTED_SHELLS)
def test_script_contains_every_subcommand(shell):
    script = generate_completion(shell)
    # Derived from the parser, so a new subcommand is covered automatically.
    for command in collect_commands(build_parser()):
        assert command.name in script
    for name in EXPECTED_COMMANDS:
        assert name in script


@pytest.mark.parametrize("shell", SUPPORTED_SHELLS)
def test_script_contains_key_options(shell):
    script = generate_completion(shell)
    for option in KEY_OPTIONS:
        # fish spells long options as `-l json`, the others as `--json`.
        assert option in script or f"-l {option[2:]}" in script


@pytest.mark.parametrize("shell", SUPPORTED_SHELLS)
def test_generation_is_deterministic(shell):
    assert generate_completion(shell) == generate_completion(shell)
    assert generate_completion(shell).endswith("\n")


def test_bash_script_structure():
    script = generate_completion("bash")
    assert "complete -o default -F _skillpack skillpack" in script
    assert "COMP_CWORD" in script
    # File/directory arguments fall back to filename completion.
    assert "compgen -f" in script
    # The completion subcommand completes its own shell choices.
    assert 'compgen -W "bash zsh fish"' in script


def test_zsh_script_structure():
    script = generate_completion("zsh")
    assert script.startswith("#compdef skillpack")
    assert "_arguments" in script
    assert "_describe 'command' commands" in script
    # File/directory arguments fall back to _files.
    assert "_files" in script
    assert "_files -/" in script
    assert "1:shell:(bash zsh fish)" in script
    # Help strings ride along for the completion menu.
    assert "scaffold a new skill folder" in script


def test_fish_script_structure():
    script = generate_completion("fish")
    assert "complete -c skillpack" in script
    assert "__fish_use_subcommand" in script
    assert "__fish_seen_subcommand_from doctor" in script
    assert "-l strict" in script
    assert "-a 'bash zsh fish'" in script
    assert "scaffold a new skill folder" in script


@pytest.mark.parametrize("shell", SUPPORTED_SHELLS)
def test_cli_prints_script_and_exits_zero(shell, capsys):
    assert main(["completion", shell]) == 0
    out = capsys.readouterr().out
    assert out == generate_completion(shell)
    assert "skillpack" in out


def test_cli_unknown_shell_exits_nonzero(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["completion", "powershell"])
    assert excinfo.value.code != 0
    assert "invalid choice" in capsys.readouterr().err


def test_generate_completion_rejects_unknown_shell():
    with pytest.raises(ValueError, match="unsupported shell"):
        generate_completion("powershell")


def test_generation_follows_the_parser():
    # A command/option that exists only in this parser must appear in the
    # script: completions are introspected, not hard-coded.
    parser = argparse.ArgumentParser(prog="skillpack")
    sub = parser.add_subparsers(dest="command", required=True)
    p_frobnicate = sub.add_parser("frobnicate", help="frobnicate a widget")
    p_frobnicate.add_argument("--wobble", action="store_true", help="wobble it")
    for shell in SUPPORTED_SHELLS:
        script = generate_completion(shell, parser)
        assert "frobnicate" in script
        assert "wobble" in script


def test_public_api_and_version():
    assert SUPPORTED_SHELLS == ("bash", "zsh", "fish")
    assert __version__ == "0.35.0"
