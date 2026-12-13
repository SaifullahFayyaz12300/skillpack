# Changelog

All notable changes to skillpack are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
