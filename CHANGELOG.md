# Changelog

All notable changes to skillpack are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.7.0] - 2026-12-15

### Added

- Config file for the default skills directory:
  `~/.config/skillpack/config.toml` with `skills_dir = "~/my-skills"`.
  `skillpack config` shows the effective directory and where it came
  from (`--json` for machines); `skillpack config --set-skills-dir PATH`
  writes it, preserving other lines. Resolution order:
  `$SKILLPACK_SKILLS_DIR`, then the config file
  (`$SKILLPACK_CONFIG` / `$XDG_CONFIG_HOME` honoured), then
  `~/.config/skills`. `~` and `$VAR` in the value expand; unknown keys
  are ignored; a malformed `skills_dir` fails loudly instead of silently
  installing into the wrong directory. Library API: `load_config`,
  `default_skills_dir`, `set_skills_dir`, `config_path`, `Config`.

### Changed

- `install`, `update`, and `doctor` now default to the configured skills
  directory, and `list`'s directory argument is optional for the same
  reason. Passing a directory explicitly still wins, as before.

## [0.6.0] - 2026-12-14

### Added

- `skillpack init <path> --from <skill>` — scaffold a new skill by copying
  one that already works: supporting files come along, caches
  (`__pycache__`, `*.pyc`, `.DS_Store`, VCS dirs) do not, the frontmatter
  `name` is rewritten to the new folder, and a declared `version` resets
  to `0.1.0`. Refuses an invalid source skill. Library API:
  `init_skill(..., from_skill=...)`.

### Changed

- `validate` quality warnings: non-portable names (not lowercase
  letters/digits/single hyphens), descriptions still containing `TODO`,
  descriptions over 280 characters, and ALL-CAPS descriptions warn without
  failing validation.

## [0.5.0] - 2026-12-14

### Added

- `skillpack inspect <archive> [--json]` — see exactly what a
  `.skillpack.zip` contains before installing it: skill name, version,
  author, description, every file with its size, and the archive's
  SHA-256. Validates the archive shape (safe paths, one top-level folder,
  parseable `SKILL.md` whose name matches) without touching disk.
  Library API: `inspect_archive`, `ArchiveInfo`, `archive_sha256`.
- `skillpack pack` now prints the archive's SHA-256 for sharing.

### Changed

- `pack` is reproducible: entries are sorted, timestamps fixed to the zip
  epoch, permissions fixed, and caches (`__pycache__`, `*.pyc`,
  `.DS_Store`, VCS dirs) are excluded — the same skill folder always
  packs to byte-identical output, so checksums actually verify.

## [0.4.0] - 2026-12-14

### Added

- Install lockfile: every `skillpack install` records the skill's exact
  source (local path, archive, or `github:` spec) and declared version in
  `<skills-dir>/.skillpack-lock.json` (atomic write; a corrupt lockfile is
  an error, never silently wiped).
- `skillpack update [name] [--target DIR]` — re-install one recorded skill
  or all of them from their lockfile sources, refreshing recorded versions.
- `skillpack list --json` — machine-readable listing including version,
  author, and recorded install source.
- `doctor` no longer flags the lockfile as a stray file.
  Library API: `read_lock`, `record_install`, `LockEntry`, `LOCK_FILENAME`.

## [0.3.0] - 2026-12-14

### Added

- `skillpack doctor [directory]` — health-check a whole skills directory:
  invalid skills, duplicate names, identical descriptions (unroutable),
  unfinished scaffold TODOs, stray files, broken symlinks, and a missing
  or empty directory, with a summary line and CI-friendly exit codes.
  `--json` for a machine-readable report, `--strict` to fail on warnings.
  Library API: `doctor`, `DoctorReport`, `DoctorIssue`.
- Optional frontmatter fields `version` (MAJOR.MINOR.PATCH) and `author`,
  exposed on `ValidationResult` and shown by `doctor`. `validate` now
  warns on unknown frontmatter fields and malformed versions instead of
  silently ignoring typos.

## [0.2.0] - 2026-12-13

### Added

- `skillpack find <keyword>` — search GitHub for skill packs (repository
  search over name, description, and topics, sorted by stars), printing a
  ready-to-run install command for each result. Optional `GITHUB_TOKEN`
  raises the API rate limit.
- `skillpack install github:owner/repo[/path][@ref]` — install a skill
  straight from GitHub: downloads the repo tarball, locates the skill
  (repo root, a named subfolder, or the single skill in a library repo;
  several skills means it lists the choices instead of guessing),
  validates it like a local install, and refuses unsafe archive entries.
- Library API: `find_skills`, `install_from_github`, `parse_github_source`,
  `GitHubSource`, `RepoResult`.

## [0.1.2] - 2026-12-13

### Changed

- Renamed the `senior-editor` example skill to `streaming-editor` and rebuilt
  it around concrete streaming-platform standards: measured loudness specs
  (online and dialogue-gated delivery grade), caption character/reading-speed
  limits, J/L-cut invisible editing, and a pass/fail QC pass. Ships with
  `edit-decision-template.md` and `qc-checklist.md` working files. The
  filmmaking skills are model-agnostic — compatible with any AI model that
  can read instructions (GPT/Astra, Claude, Gemini, open models).

## [0.1.1] - 2026-12-13

### Added

- Three filmmaking example skills for AI video creators:
  `hollywood-character` (believable character performance),
  `continuity-supervisor` (subject, light, environment, and motion continuity
  across generated clips), and `senior-editor` (pacing, sound effects, music
  editing, and final QC).

## [0.1.0] - 2026-12-13

### Added

- `skillpack init` — scaffold a new skill folder with a `SKILL.md` template.
- `skillpack validate` — check a skill folder: `SKILL.md` present, frontmatter
  parses, `name` matches the folder name, `description` is present and
  non-trivial, and relative file references in the markdown are not broken.
- `skillpack list` — list skills in a directory with their descriptions.
- `skillpack install` — copy a skill folder (or a `.skillpack.zip` archive)
  into a target skills directory; refuses to overwrite without `--force`.
- `skillpack pack` — zip a skill folder into a `.skillpack.zip` archive.
- Two example skills in `examples/`: `video-captions` and `pr-description`.
