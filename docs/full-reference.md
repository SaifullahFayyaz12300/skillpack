# skillpack

Install, check and share skills for AI assistants.

`pip install skill-pack`

An AI assistant is only as capable as the instructions it has. A *skill* is a
small, self-contained pack of instructions for one job — writing captions for
short videos, drafting a pull-request description, reviewing a contract —
written once, then reused across tools and shared with other people.
skillpack is the small command-line tool that manages those packs: it creates
them from a template, checks they are well-formed, installs them into a
skills directory, and zips them up for sharing.

Pure Python 3.10+, standard library only, no dependencies.

## The skill format

A skill is a folder. The folder name is the skill name, and it must contain a
`SKILL.md` file:

```
video-captions/
├── SKILL.md          # required: frontmatter + instructions
└── examples/         # optional: supporting files the instructions reference
    └── timing.csv
```

`SKILL.md` starts with YAML frontmatter, then the instructions in markdown:

```markdown
---
name: video-captions
description: Write timed captions for short vertical videos, synced to the voiceover.
tags: [video, captions, short-form]
---

# Video captions

Use this skill when...

## Instructions

1. ...
```

Frontmatter fields:

| Field         | Required | Meaning                                                        |
| ------------- | -------- | -------------------------------------------------------------- |
| `name`        | yes      | Skill name; must match the folder name.                        |
| `description` | yes      | What the skill does and when an assistant should use it. This is what tools match against, so make it specific. |
| `version`     | no       | Skill version, `MAJOR.MINOR.PATCH` (e.g. `1.2.0`). Shown by `doctor`. |
| `author`      | no       | Who wrote the skill. |
| `tags`        | no       | List of finding-aid tags, e.g. `tags: [video, budget]` (or a `-` block list). Carried into registry indexes by `registry build`, matched by `search`, shown by `show`/`list`. |

Unknown fields are warned about by `validate` (a typo like `descripton:`
should be visible, not silently ignored), but they do not fail validation.

`tags` is a list, written flow-style (`tags: [video, budget]`) or
block-style (`tags:` followed by indented `- video` lines). A single
scalar (`tags: video`) or an empty entry is a validation error, since
search would silently lose it; an empty list, duplicates (compared
case-insensitively), non-portable tags (anything but lowercase
letters, digits, and single hyphens — `video-editing`, `4k`), and more
than 10 tags warn without failing.

Any other files in the folder travel with the skill. Relative links and
images in `SKILL.md` must point at files that exist in the folder —
`skillpack validate` checks this.

Ready-made examples live in [`examples/`](examples/): `video-captions` and
`pr-description`, plus a filmmaking set for AI video creators —
`hollywood-character` (believable character performance),
`continuity-supervisor` (keeping subject, light, and motion continuous across
clips), and `streaming-editor` (streaming-platform editorial standards:
measured loudness, caption rules, invisible joins, pass/fail QC — with
edit-decision and QC templates). The filmmaking skills are model-agnostic:
they work with any AI model that can read instructions — GPT/Astra, Claude,
Gemini, or open models — and multimodal models that watch and hear get the
most from the QC checks.

## Install

Install from PyPI:

```bash
pip install skill-pack
```

Or install the latest development version from git:

```bash
pip install git+https://github.com/SaifullahFayyaz12300/skillpack.git
```

Or run it from a checkout without installing:

```bash
python -m skillpack.cli --help
```

## Usage

### Create a new skill

```bash
skillpack init skills/my-skill
```

Creates `skills/my-skill/SKILL.md` from a template. Refuses to overwrite an
existing folder.

Start from a skill that already works instead of a blank page:

```bash
skillpack init skills/my-new-skill --from skills/my-old-skill
```

Copies the whole folder (supporting files included, caches excluded),
rewrites the frontmatter `name` to the new folder, and resets a declared
`version` to `0.1.0` — then you edit the description and body to describe
the new skill.

### Validate a skill

```bash
skillpack validate skills/my-skill          # one skill
skillpack validate skills/* --strict        # whole library, warnings fail (CI)
skillpack validate skills/* --json          # machine-readable, one object per path
# PASS  my-skill — What the skill does and when to use it.
```

Checks that `SKILL.md` exists, the frontmatter parses, `name` matches the
folder name, `description` is present and non-trivial, and relative file
references are not broken. Exit code is non-zero when validation fails, so it
drops into CI as-is. Quality problems warn without failing: a non-portable
name (anything but lowercase letters, digits, and single hyphens), a
description still containing `TODO`, one over 280 characters, or one in
ALL CAPS. A `tags` value of the wrong shape (a scalar, an empty entry)
fails; empty/duplicate/non-portable/over-10 tag lists warn.

### Lint skill content

```bash
skillpack lint skills/my-skill              # one skill
skillpack lint skills/* --strict            # warnings fail too (CI)
skillpack lint skills/* --json              # machine-readable, one object per path
# WARN  skills/my-skill/template.md: orphan supporting file ...
# PASS  my-skill — 1 warning(s)
```

`validate` answers "is this a skill at all"; `lint` is the content-quality
pass an author runs before publishing — the problems that make a skill
confusing for the model that loads it rather than invalid. It includes the
validation findings, then checks broken relative links in supporting
markdown files (templates, examples, catalogues — `validate` only follows
`SKILL.md`; links inside code blocks are treated as examples), placeholder
text left behind (`TODO`/`TBD`/`FIXME`/lorem ipsum, with file and line), a
description that never says *when* to use the skill (the signal routers
match on), heading problems in any markdown file (skipped levels, duplicate
headings, empty sections), a `SKILL.md` with no top-level `#` title or more
than one, and supporting markdown files nothing references — an orphan
template the model will never be pointed at. Read-only; warnings fail only
under `--strict`.

### List skills

```bash
skillpack list skills/
# my-skill — What the skill does and when to use it.
# broken-one — INVALID: name 'other' does not match folder name 'broken-one'
# credit-saver — Spend fewer credits. (tags: video, budget)
skillpack list skills/ --json   # machine-readable, incl. recorded source, pin state, and tags
skillpack list                  # configured skills directory (see config)
# held-skill — A known-good skill. [pinned v1.2.0]
```

A skill pinned against updates (see `pin` below) is marked
`[pinned vX]` — `[pinned vX, installed vY]` when a forced update,
reinstall, or bump moved the installed version off the pin — and
carries `pinned` / `pinned_version` in `--json` next to the recorded
`source`.

### Find skills on GitHub

```bash
skillpack find video captions
# alice/caption-skills  ★42
#   Caption skills for short video
#   updated 2026-12-09 · topics: video, captions · Python · MIT
#   skillpack install github:alice/caption-skills
skillpack find video captions --sort updated --min-stars 10 --limit 5
skillpack find video captions --sort best-match --json
```

Searches GitHub repositories by name, description, and topics.
`--sort` orders by `stars` (the default), most recently `updated`,
or GitHub's `best-match` relevance; `--min-stars N` only shows
repositories with at least N stars; `--limit N` caps the results
(default 10). Human output shows each repository's last-updated
date, topics, language, and license when GitHub reports them.
`--json` emits `{keyword, count, results}` for tooling — each result
carries the same fields plus an `install_hint` command, and an
empty search is still valid JSON with `count: 0`. Set
`GITHUB_TOKEN` in the environment to raise the API rate limit.

### Example: install from the filmmaking-skills pack

```bash
skillpack find filmmaking
skillpack install github:SaifullahFayyaz12300/filmmaking-skills/skills/credit-saver
skillpack show credit-saver
```

`find` locates the pack on GitHub, `install` takes the one skill you want
from its `skills/` subfolder (validated first, source recorded in the
lockfile), and `show` confirms what landed and where it came from.

### Install a skill

```bash
skillpack install skills/my-skill                 # into ~/.config/skills
skillpack install skills/my-skill --target ./skills
skillpack install my-skill.skillpack.zip          # archives work too
skillpack install github:alice/caption-skills     # straight from GitHub
skillpack install github:alice/pack/skills/demo   # one skill inside a pack
skillpack install github:alice/pack@v1.2.0        # pin a branch/tag/commit
skillpack install skills/a skills/b github:alice/pack/skills/c  # batch
skillpack install skills/a skills/b --json        # per-source JSON report
```

The skill is validated before installing, wherever it came from. Installing
a whole pack that contains several skills lists the choices instead of
guessing. Existing skills are not overwritten unless you pass `--force`.

Every install is recorded in `<skills-dir>/.skillpack-lock.json` — the exact
source (local path, archive, or `github:` spec) and the skill's declared
version — so you never have to remember where a skill came from.

Several sources install in one batch: every source is attempted in
order, one failure does not stop the rest, and a summary line reports
how many landed (exit code `1` if any failed). `--json` reports each
source — name, destination, version, and recorded lockfile source, or
the error — as one object for a single source or
`{count, installed, results}` for a batch, so scripts never parse
human output. `--dry-run` previews a whole batch the same way
(`{count, ready, results}`) and installs nothing.

### Preview an install before committing to it

```bash
skillpack preview skills/my-skill                 # folder source
skillpack preview my-skill.skillpack.zip --files  # archive, list every file
skillpack preview github:alice/pack/skills/demo   # downloaded to a temp folder
skillpack preview github:alice/pack --json        # machine-readable report
skillpack install github:alice/pack --dry-run     # same preview, via install
```

`preview` answers, for every source `install` accepts, what would happen
without doing it: the skill's name, description, version, and author;
validation judged exactly as `install` would judge it (an invalid skill is
reported with its errors, not refused silently); the files and total size
that would arrive, caches excluded; the destination folder; and whether
that spot is free. The verdict is `ready`, `blocked-invalid`,
`blocked-exists` (install would need `--force`), or `blocked-same-folder`,
and the exit code is 0 only when a plain install would succeed — so a
script can gate on it. Nothing is written: no destination folder, no
lockfile entry, not even the target directory. A source that cannot be
read at all (missing folder, unsafe archive, a GitHub repo with several
skills and no path to pick one) fails with the same error `install`
would give.

### Update installed skills

```bash
skillpack update                  # every recorded skill
skillpack update my-skill         # just one
skillpack update alpha beta       # several at once
skillpack update --target ./skills
skillpack update --dry-run        # compare versions, write nothing
skillpack update alpha --force    # reinstall even if up-to-date
skillpack update --json           # per-skill JSON report
# updated: my-skill v1.2.0 -> v1.3.0 (from github:alice/pack/skills/my-skill)
# up-to-date: other-skill v1.0.0 (from /home/you/skills/other-skill) — source version matches the installed version; --force reinstalls anyway
# skipped: orphan v0.1.0 — no recorded source — reinstall it once to record its source
# summary: 1 updated, 1 up-to-date, 0 would update, 0 would check, 0 pinned, 1 skipped (no source), 0 failed
```

`update` re-installs from the lockfile source, overwriting the installed
copy, and refreshes the recorded version. Several names update in one
batch: every requested skill is attempted in order, one failure (unknown
name, deleted or invalid source) is reported and the rest still update,
and the exit code is `1` if any skill failed. With no names, every
recorded skill updates and installed folders with no lockfile entry are
reported `skipped` — there is no source to update them from; reinstall
them once to record one (skills installed before the lockfile existed
are in the same boat). A skill whose recorded local source declares the
installed version, or an older one, is `up-to-date` and not re-installed
— update never silently downgrades — unless `--force` reinstalls anyway
(the escape hatch for content changed without a version bump, and for
deliberate rollbacks). Versionless sources always reinstall, a missing
installed folder is always restored, and a skill renamed after install
updates under its new name rather than resurrecting the old one. The new
copy is staged and validated before it replaces the installed one, so a
failed update never clobbers what you have.

`--dry-run` writes nothing — no skill folder, no lockfile entry. Versions
are compared exactly as `outdated` compares them: the recorded local
source re-read (folder or `.skillpack.zip` archive), plus the registry
index (`--index FILE`, or the default registry when it exists). A newer
local version reports `would update`, an equal or older one
`up-to-date`, and a source that is gone or invalid reports the failure a
real update would hit. GitHub sources are never fetched in a dry run: a
registry entry proving a newer version reports `would update`, otherwise
the honest verdict is `would check` — a real update fetches the
repository and reinstalls, and only then knows the version (for the same
reason a real update always fetches a GitHub source instead of trusting
a matching registry entry, which can lag the repository). `--json` emits
`{target, dry_run, force, count, summary, results}`, each result carrying
`name`, `status` (`updated`, `up-to-date`, `would-update`, `would-check`,
`pinned`, `skipped-no-source`, `failed`), `ok`, `pinned`, `pinned_version`, `source`, `previous_version`,
`version`, `available_version`, `checked_via`, `destination`, `detail`,
and `error`.

### Check for updates

```bash
skillpack outdated                # configured skills directory
skillpack outdated ./skills --index registry.json
skillpack outdated --json         # machine-readable report
# OUTDATED  credit-saver 1.0.0 -> 1.2.0 (from registry; run: skillpack update credit-saver)
# OK        video-captions v1.2.0
# UNKNOWN   thumbnail-design v0.9.0 — installed from GitHub, which outdated does not fetch — add it to a registry index to check it
# summary: 3 skill(s) checked, 1 outdated, 1 up-to-date, 0 ahead, 1 unknown, 0 missing, 0 unrecorded
```

`outdated` answers the freshness question for a whole directory
at once — is there anything newer to update *to*? — and changes
nothing on disk (`update --dry-run` asks the same question for the
skills you name). The
available version comes from re-reading the recorded local source (a
folder's current `version`, or a `.skillpack.zip` archive's) and from
the registry index entry of the same name (`--index FILE`, or the
default registry when it exists); when both know one, the highest is
reported. GitHub sources are never fetched — the registry is the
offline way to know their latest version, so a GitHub-installed skill
with no registry entry reports `UNKNOWN` rather than guessing. Other
statuses: `AHEAD` (installed is newer than anything known),
`MISSING` (lockfile entry whose folder is gone), and `UNRECORDED`
(folder with no lockfile entry and no registry comparison possible;
reinstall once to record it). A pinned skill (see below) keeps its
status, is marked `[pinned]` (`"pinned": true` and the
`pinned_version` it holds in JSON), and does
not fail the check on its own: exit code is `1` when any *unpinned*
skill is outdated and `0` otherwise — `UNKNOWN`/`MISSING` are
reported but do not fail the check either — so it drops into CI or
a startup check as-is.

### Pin a known-good version

```bash
skillpack pin credit-saver              # hold it at the installed version
skillpack pin alpha beta --target ./skills
skillpack pin                           # list pinned skills (or pin --list)
skillpack pin --list --json
skillpack unpin credit-saver            # let update move it again
# pinned: credit-saver v1.2.0 — update will skip it (--force overrides; `skillpack unpin credit-saver` removes the pin)
# summary: 1 pinned, 0 unchanged, 0 failed
```

When a skill version is known-good — the prompts behave, the output
is right — `pin` records that hold in the lockfile, together with
the version pinned at (`pinned_version`) and when (`pinned_at`),
and `update` skips the skill (status `pinned`, in dry runs too)
whatever its source now holds, so a bulk update can never move it
by accident. `skillpack update credit-saver --force` is the
deliberate override: it updates and *keeps* the pin — at its
original version, so the move shows up as pin drift in `list`
(`[pinned v1.2.0, installed v1.3.0]`), `show`, `pin --list`, and
the next `update` report rather than silently redefining what was
pinned. Running `skillpack pin credit-saver` again then re-pins at
the version now installed ("this new one is known-good now");
`unpin` removes the hold and its recorded version for good.
`outdated` still reports a pinned skill with a newer version
waiting, marked `[pinned]`, but does not fail (exit `1`) for it
alone — a pin is a decision, not an action item. Only recorded
installs can be pinned, since the pin lives in the lockfile entry:
a folder installed by hand must be reinstalled once to record its
source first. Pinning and unpinning are idempotent (already-pinned
/ not-pinned is a reported no-op, re-pinning a drifted skill the
one reported change), several names pin in one batch with every
name attempted, and the exit code is `1` if any name could not be
pinned. The pin and its pinned version survive reinstalls, forced
updates, bumps, renames, and export/import bundles; `list` and
`show` report them. Lockfiles written before `pinned_version`
existed carry only the flag and read as pinned at the recorded
version. `--json` emits the per-skill report, each result carrying
`pinned_version`, `pinned_at`, and `drifted` (or, for `--list`,
`{target, count, pinned}`).

### Bump a skill's version

```bash
skillpack bump credit-saver              # patch: 1.2.3 -> 1.2.4
skillpack bump alpha beta minor --target ./skills   # same step, several skills
skillpack bump credit-saver major        # 1.2.3 -> 2.0.0
skillpack bump new-skill --set 0.1.0     # exact version; inserts the line if missing
skillpack bump credit-saver --dry-run    # report only, write nothing
skillpack bump credit-saver --json
# bumped: credit-saver v1.2.3 -> v1.2.4 — lockfile updated
# summary: 1 bumped, 0 failed
```

Editing `version:` by hand is two edits that must agree — the
frontmatter in `SKILL.md` and the lockfile entry recording the
installed version (plus the recorded hash of `SKILL.md`, or `verify`
would report the bump itself as drift). `bump` does both and touches
nothing else: only the version line changes, with its spacing,
quoting, trailing comment, and line endings kept, and the body and
every other field preserved byte-for-byte. The part to step
(`major`/`minor`/`patch`, default patch) goes after the names, and
several skills step together in one batch with every name attempted;
the exit code is `1` if any name failed. `--set X.Y.Z` sets one
skill's exact version instead — the way to version a skill that
declares none (the line is inserted after `description:`) or replace
a version arithmetic cannot read; it may move a version down, but
never to the version already declared. Versions stepped by
arithmetic must be strict `MAJOR.MINOR.PATCH` numbers: a
pre-release suffix (`1.2.3-beta`) has no unambiguous "next", so bump
refuses it and points at `--set`. A recorded install keeps its
source, install time, and pin — only the version and the `SKILL.md`
hash refresh, so drift in other files still shows in `verify`
instead of being blessed; an unrecorded skill bumps fine and stays
unrecorded. A skill invalid for other reasons (short description,
name/folder mismatch) still bumps: only what bump itself depends on
(a real folder, a parseable `SKILL.md`, a readable version) can
refuse it. `--dry-run` prints the would-be versions and writes
neither file; `--json` emits `{target, dry_run, count, summary,
results}`.

### Prune the junk out of the library

```bash
skillpack prune                   # configured skills directory
skillpack prune ./skills --dry-run   # report only, delete nothing
skillpack prune --json            # --target ./skills is the older spelling
# pruned: old-skill (orphan-lock) — lockfile entry with no folder (was from github:alice/pack) — update would resurrect it
# pruned: hollow (empty-dir) — folder holding no real files — loads as nothing
# pruned: alpha/__pycache__ (cache) (2.0 KiB) — cache inside a skill folder
# summary: 3 item(s) pruned (2.0 KiB reclaimed)
```

`doctor` reports what is wrong with a library; `prune [DIR]` removes
the parts that are unambiguously junk and can never be a skill:
orphan lockfile entries whose folder is gone (left in place,
`update` would resurrect a skill you deleted by hand), empty
folders holding no real files (including folders holding only
caches, and empty sub-folders inside a skill), broken symlinks, and
caches (`__pycache__`, `.pytest_cache`, `.mypy_cache`,
`.ruff_cache`, `.DS_Store`, `Thumbs.db`, stray `.pyc`/`.pyo` — at
the top level or inside skill folders; they are already excluded
from packs, hashes, and bundles, prune deletes the bytes instead of
just ignoring them, and reports how many bytes each item reclaims).
Anything with real content is never touched — a folder holding
files (a valid skill above all), a stray file, a working symlink,
and hidden folders (including a skill's own `.git`) all stay exactly
as found; their fate is your call via `remove` or by hand, and
symlinks are never followed. `--dry-run` prints the same list and
deletes nothing. Exit codes: 0 when the library is clean or
everything found was pruned (a dry run that finds junk still exits
0 — it is a report, not a failure), 1 when the directory does not
exist or an item cannot be deleted, 2 when DIR and `--target` name
different directories. `--json` emits `{target, dry_run, count,
total_bytes, summary, items}`.

### Verify installed files have not drifted — and check archives before installing

```bash
skillpack verify                  # configured skills directory
skillpack verify credit-saver     # just the named skills
skillpack verify --target ./skills --json
# OK            credit-saver
# MODIFIED      video-captions
#               changed: SKILL.md
#               added:   notes.txt
#               reinstall to restore: skillpack update video-captions --force
# summary: 2 skill(s) checked, 1 ok, 1 modified, 0 missing, 0 no-baseline, 0 unrecorded

skillpack verify credit-saver.skillpack.zip   # a packed skill, before installing
skillpack verify library-bundle.zip           # a whole-library bundle
skillpack verify ./skills/credit-saver ./skills   # a skill folder, a library
skillpack verify credit-saver.skillpack.zip --strict --json
# OK    credit-saver.skillpack.zip (archive credit-saver v1.2.0, 3 file(s))
#       sha256: 9f2c…
# summary: 1 path(s) checked, 1 ok, 0 with warnings, 0 with problems
```

`outdated` asks whether something newer exists; `verify` asks whether
what is installed is still what was installed. Every `install` and
`update` records a SHA-256 for each installed file in the lockfile,
and `verify` recomputes them, naming files that were changed, added,
or removed since — a hand-edited SKILL.md, a deleted template, an
extra file dropped into the folder. Caches (`__pycache__`, `.pyc`,
`.DS_Store`) never count as drift, and `rename` re-records the hashes
for the rewritten name. Other statuses: `MISSING` (lockfile entry,
folder gone), `NO-BASELINE` (installed before hashes were recorded —
reinstall or `update --force` once to record one), and `UNRECORDED`
(folder with no lockfile entry).

Pass paths instead of (or mixed with) bare names and `verify` checks
what you were sent before anything is installed. A `.skillpack.zip`
archive is read back member by member: CRC corruption, unsafe paths
(absolute, drive-letter, backslash, `..`), duplicate entries, and
symlinks are problems, and the archive must hold exactly one skill
folder whose `SKILL.md` parses and whose declared name matches the
folder. A single-skill archive carries no recorded hashes, so its
SHA-256 is printed for comparison against the sender's. A bundle
(`export` output) gets all of that plus manifest agreement: the
manifest must match the folders inside exactly, each skill's
name/version must match it, the bundled lockfile must be present
exactly when the manifest says so, and where that lockfile recorded
file hashes the archived files must still match them, with
changed/added/removed files named. A skill folder path is validated
and compared against the lockfile entry in its parent directory; a
library directory path runs the whole-library check. One bad path
never stops the rest of the batch, and duplicates are checked once.
Read-only throughout; exit code is `0` when everything checks out,
`1` when any problem is found (drift, missing, corrupt or unsafe
archive, manifest disagreement), and `2` for a contradictory
invocation (`--target` with no bare name for it to apply to).
Warnings — unrecorded or no-baseline skills, cache junk inside an
archive — are reported but fail only under `--strict`, in both the
name and path forms. `--json` emits `{strict, ok, summary, results}`
for paths (each result: path, kind, status, name, version, sha256,
file count, problems, warnings, per-skill entries) and the original
`{directory, entries, summary}` plus `strict`/`ok` for names.

### Freeze a library recipe, restore it anywhere

```bash
skillpack freeze --output skills-freeze.json   # name/source/version per skill
skillpack freeze > skills-freeze.json          # or pipe the JSON
skillpack restore skills-freeze.json --target ./skills --dry-run
skillpack restore skills-freeze.json --target ./skills
# INSTALLED  credit-saver — installed to ./skills/credit-saver
# SKIPPED    thumbnail-design — already installed (pass --force to overwrite)
# summary: 2 skill(s), 1 installed, 1 skipped, 0 failed
```

`export` backs up the folders themselves; `freeze` records only the
recipe — each skill's name, recorded source, and version — as one
small JSON file you can commit, share, or carry to a new machine.
`restore` re-installs every entry from its recorded source (local
folder, archive, or `github:` spec) through the same path as
`install`, so validation, lockfile recording, and file hashes behave
exactly as a manual install. Every entry is attempted, one dead
source never blocks the rest, already-installed skills are skipped
unless `--force`, and a source that now declares a different skill
name than the freeze recorded is refused before anything installs.
Folders with no lockfile entry have no source to freeze, so they are
named as unrecorded instead of silently dropped. Exit code is `1`
when a freeze would be empty or any restore entry failed.

### Measure your library

```bash
skillpack stats                  # configured skills directory
skillpack stats ./skills --sort size   # largest first (or: words)
skillpack stats --json           # machine-readable report
# OK    credit-saver v1.2.0  18.4 KiB, 4 file(s), 2,310 word(s) of instructions, from github:alice/filmmaking-skills/skills/credit-saver
# stats: 14 skill(s) (14 valid, 0 invalid), 41 file(s), 212.0 KiB, 24,905 word(s) of instructions in ~/.config/skills
#   versioned 9/14, authored 6/14, recorded 11/14; sources: 8 github, 3 local, 3 unrecorded
```

`list` names the skills and `doctor` judges their health; `stats`
measures the library itself, read-only: per skill, total size and file
count (caches excluded, as in `pack`), SKILL.md lines and words — the
instruction text an assistant would actually load — version, author,
and recorded source. The summary adds valid/invalid counts,
version/author/recorded coverage, a source breakdown (GitHub, local
folder, archive, unrecorded), and the largest and longest skills.
Invalid folders are measured with their errors shown, and lockfile
entries whose folder was deleted by hand are named as orphans with
the `remove` command that cleans them up.

### Count your tags

```bash
skillpack tags                   # configured skills directory
skillpack tags ./skills          # a specific directory
skillpack tags --json            # machine-readable report
# video  3 skill(s): alpha, beta, gamma
# budget  1 skill(s): alpha
# untagged  1 skill(s): plain
# tags: 3 distinct tag(s) across 4 skill(s) (3 tagged, 1 untagged) in ./skills
```

`list` shows each skill's tags one skill at a time and `search`
matches a tag you already know; `tags` is the library-wide census —
every distinct declared tag with how many installed skills carry it
(and which ones), most-used first with alphabetical ties, plus the
skills declaring no tags at all, so coverage gaps and near-duplicate
spellings are visible at a glance. Counting is case-insensitive, as
validation de-duplicates: `Video` on one skill and `video` on
another are one tag with two skills, shown in the first spelling
met. Invalid folders are counted too — a broken skill's declared
tags are still its tags — with the invalid total in the summary.
Read-only; `--json` emits `{directory, summary, tags, untagged}`.

### Find related skills

```bash
skillpack related credit-saver                  # configured skills directory
skillpack related credit-saver --target ./skills --limit 5
skillpack related credit-saver --json           # machine-readable report
# related to credit-saver:
#   caption-writer  score 18 — shared tag(s): video (+10); referenced by it (+8)
#   budget-planner  score 3 — shared word(s): budget, credits, spend (+3)
```

`related` answers "I use this skill, what else goes with it?" by
scoring every other installed skill transparently, strongest
signal first: shared declared tags (10 points each, matched
case-insensitively as in `tags`), direct references either way
under `graph`'s definition (8 points per direction, so a mutual
cross-reference scores 16), and shared meaningful description
keywords (1 point each, capped at 5 so a wordy description never
outranks a shared tag; common stopwords are removed). Results are
ranked by score with alphabetical ties, each line carries its
reasons, the named skill never recommends itself, and zero scores
are dropped — no match prints `no related skills` and exits 0.
`--limit N` caps the list (default 10). A path-like or unknown
name and a missing directory are errors, as in `show`. Read-only;
`--json` emits `{directory, name, limit, related}` with each
entry's score, shared tags, reference directions, shared words,
and reasons.

### Find near-duplicate skills

```bash
skillpack duplicates                           # configured skills directory
skillpack duplicates ./skills --threshold 0.9  # stricter similarity line
skillpack duplicates --json                    # machine-readable report
# alpha <-> beta  similarity 1.00 — exact-body (description 0.00, body 1.00)
# caption-writer <-> captions-pro  similarity 0.82 — similar-description (description 0.82, body 0.41)
# duplicates: 2 pair(s) in 2 group(s) (1 exact-body) across 12 skill(s) checked in ./skills
```

`related` recommends skills that go together; `duplicates` is the
opposite library-hygiene check — did the same skill get installed
twice under two names, or are two skills so alike one is
redundant? Every pair is compared three ways: an identical
normalised `SKILL.md` body hash (`exact-body`, similarity 1.00;
frontmatter may differ, cosmetic whitespace is ignored), or
description/body token-set Jaccard similarity at or above
`--threshold` (default 0.8; `similar-description` /
`similar-body`). Text is case-folded into word tokens and the
score is shared tokens over all distinct tokens, so it is
transparent and stable. Each pair is listed once, strongest
first, with its reasons and both component scores, and pairs
group into connected clusters — three copies form one group.
Empty bodies and descriptions never match, and folders without a
`SKILL.md` are skipped. Exit code is 1 when any duplicate pair
is found (so CI can gate on a redundant library) and 0 when the
library is clean; `--threshold` must be greater than 0 and at
most 1. Read-only; `--json` emits `{directory, threshold,
summary, pairs, groups}`.

### Measure completeness coverage

```bash
skillpack coverage                      # configured skills directory
skillpack coverage ./skills --strict    # exit 1 if any skill is incomplete
skillpack coverage ./skills --min 75    # exit 1 if any skill scores below 75%
skillpack coverage --json               # machine-readable report
#   bare  12% — missing: version, author, tags, template, example, supporting-files, references
#   full  100% — complete
# coverage: 1 complete, 1 incomplete, mean 56% across 2 skill(s) in ./skills
#   by check: description 2/2, version 1/2, author 1/2, tags 1/2, template 1/2, example 1/2, supporting-files 1/2, references 1/2
```

`audit` asks whether the library is healthy and `stats` how big it
is; `coverage` asks what each skill is still missing before it is a
complete, shareable package. Every skill is checked against the same
eight items — description, version, author, tags, a template file,
an example (file or heading), supporting files, and references
(a Markdown link in the body) — and scored as the percentage
present. Skills list most-incomplete first, so the output is a work
list, and the summary counts each item across the library so the
most common gap is visible at a glance. Exit code is 0 by default;
`--strict` exits 1 when any skill is incomplete and `--min N` when
any skill scores below N, so CI can gate on a completeness floor.
Read-only; `--json` emits `{directory, checks, summary, skills}`.

### Browse the library as an HTML catalog

```bash
skillpack catalog                              # HTML page to stdout
skillpack catalog ./skills -o catalog.html     # write one shareable file
skillpack catalog ./skills --title "Team Skills" -o catalog.html
# catalog: 12 skill(s) (11 valid, 1 invalid) from ./skills -> catalog.html
```

`list` names the skills and `show` details one; `catalog` renders the
whole library as a single self-contained HTML page you can open in any
browser or share as one file. Every skill gets a card — name,
description, version and author, declared tags, validation status with
its errors and warnings (a broken skill is shown, never silently
dropped), file and `SKILL.md` word counts, and the recorded install
source when the lockfile has one. A search box plus status and tag
filters narrow the cards in place. The page carries its own inline CSS
and JavaScript — no external assets, fonts, or network requests — every
piece of skill content is HTML-escaped, and ordering is deterministic
(skills by name, no timestamp), so regenerating an unchanged library
produces the identical file. Without `-o` the page goes to stdout;
invalid skills do not fail the command.


### Index the library in a README

```bash
skillpack index                                # Markdown table to stdout
skillpack index ./skills -o INDEX.md           # write the index file
skillpack index ./skills --title "Team Skills" -o README-skills.md
skillpack index ./skills --json                # machine-readable report
# index: 12 skill(s) (11 valid, 1 invalid) from ./skills -> INDEX.md
```

`catalog` renders an HTML page to browse; `index` renders the same
library as a Markdown table you can commit as (or paste into) a
README — one row per skill with its name, description, version,
author, recorded install source, and status. Invalid skills are
shown with their validation errors in the status column, never
silently dropped, and missing version/author/source values render
as an em dash. Output is deterministic — skills sorted by name, no
timestamp and no local path embedded — so regenerating an unchanged
library produces the identical file and the diff only moves when
the library does. Pipes and newlines in skill content are escaped,
so a description cannot break the table. Without `-o` the index
goes to stdout and nothing is written; `--json` emits
`{directory, title, summary, skills}` instead of Markdown.

### Changelog what changed between two snapshots

```bash
skillpack freeze -o before.json                 # snapshot before an upgrade round
skillpack changelog before.json ~/.config/skills          # Markdown to stdout
skillpack changelog before.json ~/.config/skills -o CHANGES.md
skillpack changelog old-skills/ new-skills/ --check       # exit 1 if anything changed (CI)
skillpack changelog before.json after.json --json         # machine-readable report
# changelog: 1 added, 0 removed, 2 changed, 9 unchanged (freeze -> directory) -> CHANGES.md
```

`diff` compares two versions of one skill; `changelog` compares two
whole libraries and renders the result as Markdown for release notes
or a pull-request description: skills added, skills removed, and
skills whose version (with upgrade/downgrade direction), recorded
source, pin state, or description changed, plus an unchanged count.
Each side may be a skills directory, a freeze file, or a lockfile
(`.skillpack-lock.json`), in any combination — freeze before an
upgrade round, then changelog the freeze file against the live
library, or keep a freeze file in git and gate CI on `--check`.
Fields a snapshot shape cannot know are never reported as changed: a
freeze file records no pin state or description, and an unrecorded
folder has no source, so those compare as unknown rather than as a
removal. Output is deterministic — skills sorted by name, no
timestamp and no local path in the Markdown — and names and sources
are escaped so they cannot smuggle in Markdown of their own. Without
`-o` the changelog goes to stdout and nothing is written; `--json`
emits `{title, old, new, summary, any_changes, added, removed,
changed, unchanged}`.

### Generate a README for a skill or library

```bash
skillpack readme skills/my-skill               # one skill: README to stdout
skillpack readme skills/my-skill --write       # write skills/my-skill/README.md
skillpack readme ./skills --write              # a README in every skill folder
skillpack readme ./skills --write --force      # overwrite existing READMEs
skillpack readme ./skills --json               # machine-readable report
# readme: my-skill -> skills/my-skill/README.md (written)
# readme: 1 skill(s), 1 written, 0 skipped, 0 invalid
```

`index` renders the whole library as one table; `readme` renders the
per-skill document a visitor to a skill folder expects: title and
description from the `SKILL.md` frontmatter, version/author/tags when
declared, a generic install/usage hint, and a listing of the skill's
files with sizes. `PATH` is one skill folder (it contains `SKILL.md`)
or a library directory whose subfolders containing `SKILL.md` are its
skills. Output is deterministic — skills and files sorted, no
timestamp or local path embedded, and the generated `README.md` never
lists itself — so regenerating an unchanged skill produces the
identical file; frontmatter content is Markdown-escaped, and caches
are excluded from the file listing. Without `--write` nothing is
written (a single skill prints to stdout; a library previews each
README under an HTML-comment separator); `--write` refuses to
overwrite an existing `README.md` — reported skipped — unless
`--force`, and never writes through a symlinked `README.md` or into a
symlinked library subfolder. An invalid skill still gets a README,
with a Validation section listing its errors. Exit code is 0 when
every skill is valid and nothing was skipped, 1 when any skill is
invalid, any README was skipped, or `PATH` is not a skill/library;
`--json` emits `{path, kind, summary, skills}` with each skill's
status (`generated`/`written`/`skipped`).

### Format SKILL.md frontmatter

```bash
skillpack fmt skills/my-skill            # rewrite in place if needed
skillpack fmt ./skills                   # format every skill in a library
skillpack fmt ./skills --check           # write nothing; exit 1 if any would change (CI)
skillpack fmt ./skills --diff            # like --check, with a unified diff per skill
skillpack fmt ./skills --json            # machine-readable report
# fmt: my-skill: reformatted (frontmatter field order)
# fmt: 1 skill(s), 0 unchanged, 1 changed, 1 written, 0 error(s)
```

Skills are hand-written in many editors, so a library accumulates every
frontmatter style at once. `fmt` is the one canonical shape: fields in a
fixed order (`name`, `description`, `version`, `author`, `tags`, then any
other fields alphabetically — unknown fields are kept, never dropped),
lists in flow style (`tags: [video, captions]`), scalars unquoted unless
quoting keeps the value unambiguous (a description containing `: ` is
quoted, which strict YAML readers require), exactly one blank line after
the frontmatter, LF line endings, and exactly one trailing newline. The
instruction body is otherwise untouched, formatting is idempotent, and an
already-canonical file is not rewritten. `PATH` is one skill folder or a
library directory, as with `readme`. A skill whose frontmatter does not
parse, contains comment lines formatting would drop, or would need
writing through a symlink is reported as an error and left untouched,
without stopping the rest; a skill that merely fails validation still
formats. Exit code: 0 when every skill is canonical or was written, 1 on
any error, or under `--check`/`--diff` when anything would change;
`--json` emits `{path, kind, check, any_changes, summary, skills}`.

### View and edit frontmatter fields

```bash
skillpack frontmatter skills/my-skill                       # show the parsed fields
skillpack frontmatter skills/my-skill/SKILL.md              # the file itself works too
skillpack frontmatter skills/my-skill --set author=Jane     # set one field
skillpack frontmatter skills/my-skill --set 'tags=[video, captions]'
skillpack frontmatter skills/my-skill --unset version --json
# skills/my-skill/SKILL.md frontmatter: 4 field(s) (updated: unset version)
#   name: my-skill
#   description: ...
#   tags: [video, captions]
#   author: Jane
```

`show` describes a whole skill and `fmt` rewrites frontmatter into one
canonical shape; `frontmatter` answers the small questions — what fields
does this skill declare, and can I change one without opening an editor?
With no `--set`/`--unset` it only reads: fields in file order (lists
flow-style), plus the frontmatter validation errors and warnings
`validate` would report, so a broken skill can be inspected before
fixing it; exit 1 when validation errors exist.

Edits are surgical, like `bump`: only the named fields' lines change.
Other fields keep their spelling, quoting, and position, comments
outside an edited field's block survive, and everything from the
closing `---` onward — the body — is preserved byte for byte, line
endings included. A new field is appended after the last existing one;
setting a field replaces its line (and its `-` block-list items) with
one canonical `key: value` line. Known fields (`name`, `description`,
`version`, `author`, `tags`) and custom fields are both welcome — a
custom field earns `validate`'s unknown-field warning, never a refusal.
`--set KEY=VALUE` is repeatable, a value written `[a, b]` is a list,
and `--unset KEY` removes a field.

The result is validated before anything is written, with `validate`'s
frontmatter rules: `name` present and matching the folder,
`description` present and long enough, `tags` a list of non-empty
tags, no list where a scalar belongs. An edit whose result would be
invalid (`--unset name`, a too-short description) is refused with the
reasons and the file is left untouched; warnings never block, and body
problems (broken links) are `validate`'s job, so they never block a
frontmatter fix either. Setting a field to the value it already has
writes nothing. A missing path, a folder without `SKILL.md`, a
symlinked path, folder, or `SKILL.md`, non-UTF-8 content, and
frontmatter that does not parse are all refused; the write itself is
atomic (temporary file, then rename, permissions kept). `--json` emits
`{path, skill_file, fields, changed, set, unset, errors, warnings,
note}`.

### Table of contents for SKILL.md

```bash
skillpack toc skills/my-skill            # print the TOC, write nothing
skillpack toc ./skills                   # every skill in a library
skillpack toc skills/my-skill --write    # insert/refresh it in SKILL.md
skillpack toc ./skills --write --max-depth 2
skillpack toc ./skills --json            # machine-readable report
# - [Workflow](#workflow)
#   - [Step one](#step-one)
# - [Rules](#rules)
```

Long instruction files are hard to navigate. `toc` reads the
headings in `SKILL.md` (one skill folder, or every skill in a
library directory, as with `fmt`) and renders the H2 headings down
to `--max-depth` (default 3) as a nested Markdown list of GitHub
anchor links: lowercase, punctuation stripped, spaces to hyphens,
repeated headings suffixed `-1`/`-2` in document order — counting
the H1 title and deeper-than-`--max-depth` headings, exactly as
GitHub numbers them, so links never point at the wrong twin. The
H1 itself is not listed, inline formatting (links, code spans,
emphasis) is reduced to plain text, and headings inside fenced
code blocks, frontmatter, or an existing TOC block are skipped.

By default nothing is written. `--write` puts the TOC between
`<!-- skillpack:toc -->` and `<!-- /skillpack:toc -->` markers in
`SKILL.md` — refreshing an existing block in place, or creating
it after the H1 when there are no markers — idempotently, with an
atomic write that keeps the file's permissions and line-ending
style; an already-current file is not rewritten. A skill with
malformed markers (lone, duplicated, or reversed) or one that
would need writing through a symlink is reported as an error and
left untouched, without stopping the rest; a skill with no
headings in range has an empty TOC. Exit code: 0 when every skill
printed or was written/unchanged, 1 on any error; `--json` emits
`{path, kind, write, max_depth, summary, skills}` with each
skill's entries (level, text, anchor, line) and rendered Markdown.

### Paste a skill into any assistant

```bash
skillpack prompt skills/my-skill              # one prompt, to stdout
skillpack prompt ./skills                     # every skill in a library
skillpack prompt skills/my-skill --no-files   # body only, files listed
skillpack prompt skills/my-skill -o prompt.md # write it to a file
skillpack prompt ./skills --json              # machine-readable report
# # Skill: my-skill
#
# > What the skill does and when to use it.
#
# <instruction body, then supporting files in fenced blocks>
```

Skill folders only work in tools that know how to load them. `prompt`
flattens a skill — or every skill in a library, separated by a
horizontal rule — into one self-contained Markdown document to paste
into any chat window or API call: the frontmatter as a title,
description quote, and version/author/tags line, the instruction body
verbatim, then each supporting text file inlined in a fenced block
(sorted by path, fence longer than any backtick run inside the file).
Inlining is conservative because the result leaves the machine:
hidden files (`.env` and friends), symlinks, binary files, and files
over `--max-file-bytes` (default 65536) are listed as omitted with
their size, never inlined or silently truncated; `--no-files` lists
supporting files by name only. A skill whose frontmatter does not
parse still renders, whole file included with a note. Nothing is
written unless `-o FILE` is given (the `--json` report goes there
too); errors go to stderr so stdout stays paste-clean. Exit code: 0
when every skill rendered, 1 on any error; `--json` emits
`{path, kind, include_files, max_file_bytes, summary, skills,
markdown}`.

### See the shape of a library

```bash
skillpack tree                        # current directory
skillpack tree ./skills               # every skill in a library
skillpack tree skills/my-skill        # one skill folder
skillpack tree ./skills --depth 1     # skills only, no files
skillpack tree ./skills --sizes       # + file sizes, folder totals
skillpack tree ./skills --json        # machine-readable tree
# skills/
# ├── alpha/  [✓ v1.2.0 by Ada]
# │   ├── SKILL.md
# │   └── examples/
# │       └── timing.csv
# └── beta/  [✗ invalid: description is too short ...]
#
# 2 skill(s) (1 valid, 1 invalid), 1 folder(s), 3 file(s), 0 symlink(s)
```

`list` names the skills and `stats` measures them; `tree` shows the
shape — each skill marked valid or invalid (with the first error),
version and author when declared, and its supporting files nested
underneath. `PATH` is one skill folder or a library directory
(default: the current directory); stray folders, loose files, and
hidden entries in a library are drawn too, unmarked, because seeing
them is usually why the tree was asked for. Ordering is
deterministic: folders before files, each group sorted
case-insensitively, `SKILL.md` first among a skill's files.
Symlinks are shown as `name -> target` and never followed, and
caches (`__pycache__`, `.git`, `.pytest_cache`, `.DS_Store`,
`*.pyc`) are excluded. `--depth N` limits the levels drawn below
`PATH` (1 = immediate children only; cut-off folders get a `…`
line), and `--sizes` annotates files and recursive folder totals —
the real totals, even where `--depth` hides the files inside.
Nothing is written. Exit code: 0 when every skill is valid, 1 when
any skill is invalid or `PATH`/`--depth` is bad; `--json` emits
`{path, kind, depth, sizes, summary, tree}` with the same nodes
(name, root-relative path, kind, size, symlink target,
valid/version/author/errors, truncated flag, children).

### Check every Markdown link

```bash
skillpack links                       # current directory
skillpack links ./skills              # every skill in a library
skillpack links skills/my-skill       # one skill folder
skillpack links skills/my-skill/SKILL.md   # one Markdown file
skillpack links ./skills --strict     # exit 1 if any link issue exists
skillpack links ./skills --json       # machine-readable report
skillpack links ./skills -o links.txt # write the report to a file
# ./skills (library): 12 file(s), 40 link(s), 18 relative, 12 external, 6 anchor-only, 2 mailto, 1 other-scheme, 1 broken, 1 issue(s), 0 error(s)
# alpha/SKILL.md — 3 link(s), 1 reference definition(s), 1 issue(s)
#   line 9: [guide](guide.md) — relative, ok
#   line 11: [gone](nope.md) — relative, MISS broken
#   reference [g]: guide.md (line 20, 1 use(s))
```

`anchors` is the close look at fragment links alone and `images`
at pictures alone; `links` is the whole inventory — every inline
(`[text](target)`, `<target with spaces>` form and titles),
reference-style (`[text][label]`, collapsed, shortcut; every
`[label]: target` definition inventoried with its use count, the
first definition winning), autolink (`<https://…>`, `<mailto:…>`,
`<name@example.com>`), and HTML `<a href="…">` link in every
Markdown file under a skill folder or library (or one single
`.md` file), image references included and marked as images.
Each link is classified relative (internal), external `http(s)://`
(or protocol-relative `//host`), anchor-only (`#fragment`),
`mailto:`, or other scheme (`tel:`, `ftp:`, …), plus absolute for
site-root `/path`, drive-letter, and `file:` targets. Relative
targets are resolved against the linking file's folder with any
`#fragment`/`?query` stripped and the path URL-decoded, and must
exist on disk; a fragment on a Markdown target must match a
heading or explicit HTML anchor (GitHub slug rules, duplicate
headings suffixed `-1`, `-2`, ...). External links are listed but
never fetched — no network, ever — and a site-root path is listed
unchecked, because no site root is known here. Issues, with line
numbers: broken relative targets, empty destinations, bare `#`
or trailing-`#` empty fragments, broken fragments, unresolved or
duplicate reference definitions, targets reached through a
symlink, unreadable fragment targets, and `http(s)://` targets
with no host. Frontmatter, fenced code, code spans, and HTML
comments are skipped, and footnote references are not links.
Symlinks are never followed and caches are excluded. A file that
cannot be read as UTF-8 is an error on that file without stopping
the rest. Without `-o` nothing is written; `-o FILE` writes the
report (or the `--json` report) atomically — temporary file, then
rename, keeping an existing file's permissions, refusing a
symlinked destination and refusing to overwrite any scanned
source file. Exit code: 0 normally, 1 on a read error or a bad
`PATH` (and with `--strict`, on any issue — external links alone
never fail it); `--json` emits `{path, kind, summary, files,
links}` with each file's links (source, line, column, text,
target, legacy kind, category, style, reference, title, scheme,
image flag, existence, status, issues), reference definitions,
and issues, plus the flat link list older consumers read.

### Outline headings and section sizes

```bash
skillpack outline skills/my-skill            # every Markdown file in a skill
skillpack outline ./skills                   # every skill in a library
skillpack outline skills/my-skill/SKILL.md   # one Markdown file
skillpack outline ./skills --max-depth 2     # list H1-H2 only
skillpack outline ./skills --json            # machine-readable report
# skills/my-skill (skill): 1 file(s), 2 section(s), 42 word(s)
# SKILL.md — 42 word(s), 2 section(s)
#   # my-skill (#my-skill) — 5 own / 42 total word(s), line 6
#     ## Workflow (#workflow) — 37 own / 37 total word(s), line 12
```

`outline` shows the shape of the writing: every Markdown file under a
skill folder or library (or one single `.md` file), each file's
headings nested as a tree with GitHub anchors (duplicates suffixed
`-1`, `-2`, ...). Every section reports *own* words — written
directly under the heading — and *total* words including subsections,
so a bloated section, or a heading with almost nothing under it, is
visible at a glance; words before the first heading are the preamble.
Frontmatter, fenced code blocks (a `#` inside one is not a heading),
HTML comments, and reference-link definitions do not count.
`--max-depth N` (1-6, default 6) limits which headings are listed;
words under a hidden deeper heading still roll into its ancestors'
totals, and anchors still number it, as GitHub does. Symlinks are
never followed and caches are excluded; nothing is written. A file
that cannot be read as UTF-8 is reported as an error on that file
without stopping the rest. Exit code: 0 when every file read cleanly,
1 on a read error or a bad `PATH`/`--max-depth`; `--json` emits
`{path, kind, max_depth, summary, files}` with nested sections
(level, text, anchor, line range, own/total words, children).

### Extract fenced code blocks

```bash
skillpack codeblocks skills/my-skill            # every Markdown file in a skill
skillpack codeblocks ./skills                   # every skill in a library
skillpack codeblocks skills/my-skill/SKILL.md   # one Markdown file
skillpack codeblocks ./skills --lang python     # one language only
skillpack codeblocks ./skills --json            # machine-readable report
skillpack codeblocks ./skills -o blocks.txt     # write the report to a file
# skills/my-skill (skill): 1 file(s), 1 code block(s), 2 line(s), 15 byte(s)
# SKILL.md — 1 code block(s)
#   lines 9-12, python, 2 line(s), 15 byte(s)
#   ```python
#   x = 1
#   print(x)
#   ```
```

`codeblocks` is the other side of `outline`: instead of ignoring
fenced code, it extracts every fenced block (`` ``` `` or `~~~`) from
every Markdown file under a skill folder or library (or one single
`.md` file), with its source file, line range, language (the first
word of the info string; the whole info string is kept too), line and
byte counts, and the code itself. `--lang LANG` keeps only that
language, case-insensitively (`--lang ""` keeps only unlabeled
blocks). Fence rules follow CommonMark: a closing fence uses the same
character, is at least as long as the opening one, and carries no
info string, so a block can contain shorter fences; a block never
closed runs to the end of the file and is flagged `unclosed` rather
than dropped. Indented (four-space) code blocks are not extracted,
and frontmatter is skipped. Symlinks are never followed and caches
are excluded. A file that cannot be read as UTF-8 is reported as an
error on that file without stopping the rest. Without `-o` nothing is
written; `-o FILE` writes the report (or the `--json` report)
atomically — temporary file, then rename, keeping an existing file's
permissions, refusing a symlinked destination — and prints a one-line
summary. Exit code: 0 when every file read cleanly, 1 on a read error
or a bad `PATH`; `--json` emits `{path, kind, lang, summary, files}`
with each block's source, line range, language, info, line/byte
counts, closed flag, and content.

### Find duplicate file contents

```bash
skillpack dupfiles ./skills              # every skill in a library
skillpack dupfiles skills/my-skill       # one skill folder
skillpack dupfiles                       # current directory
skillpack dupfiles ./skills --strict     # exit 1 if duplicates exist (CI)
skillpack dupfiles ./skills --json       # machine-readable report
# ./skills (library): 42 file(s) scanned, 1 duplicate group(s), 2 redundant cop(ies), 1024 wasted byte(s)
#   512 byte(s) each, 3 copies, 1024 wasted byte(s), sha256:9f2c1ab4d5e6
#     alpha/template.md
#     beta/template.md
#     gamma/template.md
```

`duplicates` judges whole skills against each other; `dupfiles` is the
file-level counterpart — every regular file under a skill folder or
library grouped by byte-identical content, so a template, image, or
data file copied into several skills shows up as one group with the
bytes the extra copies waste. Files are grouped by size first and only
same-size files are hashed (SHA-256, streamed), so unique-size files
are never read; empty files group together with zero wasted bytes,
and hard links to one inode are listed as copies but waste nothing.
Symlinks are never followed (a symlinked `PATH` is refused, symlinked
files/folders inside are skipped and counted) and caches are
excluded. A file that cannot be read is reported as an error without
stopping the rest. Nothing is written or deleted. Exit code: 0
normally, 1 on a read error or a bad `PATH`, and with `--strict` also
1 when any duplicate group is found; `--json` emits
`{path, kind, summary, groups, errors}` with each group's full
SHA-256, size, copies, redundant copies, distinct inodes, wasted
bytes, and paths.

### Extract Markdown tables

```bash
skillpack tables skills/my-skill            # every Markdown file in a skill
skillpack tables ./skills                   # every skill in a library
skillpack tables skills/my-skill/SKILL.md   # one Markdown file
skillpack tables ./skills --strict          # exit 1 if any table is defective
skillpack tables ./skills --json            # machine-readable report
skillpack tables ./skills -o tables.txt     # write the report to a file
# ./skills (library): 12 file(s), 3 table(s), 14 row(s), 0 issue(s)
# alpha/SKILL.md — 1 table(s)
#   lines 9-13, 2 column(s), 3 row(s), alignments: left, right
#       | Option | Cost |
#       | Fast | 10 |
```

Skills keep decision matrices and option lists in GitHub-flavoured
Markdown tables; `tables` extracts every one from every Markdown file
under a skill folder or library (or one single `.md` file) with its
source file, line range, headers, column alignments (`left`/`center`/
`right`/`none`), and body rows as data. Leading/trailing pipes are
optional; an escaped pipe (`\|`) and a pipe inside a backtick code
span are cell text, not delimiters; frontmatter and fenced code blocks
are skipped, so a table shown as an example is not data. Defects are
reported, not dropped: a ragged row is padded with empty cells or
truncated to the header width, a delimiter row of the wrong width is
normalised the same way, and empty (past the corner column) or duplicate headers are flagged —
each issue carries its line number, and `--strict` exits 1 when any
issue exists, for CI. Symlinks are never followed and caches are
excluded. A file that cannot be read as UTF-8 is reported as an error
on that file without stopping the rest. Without `-o` nothing is
written; `-o FILE` writes the report (or the `--json` report)
atomically — temporary file, then rename, keeping an existing file's
permissions, refusing a symlinked destination. Exit code: 0 normally,
1 on a read error or a bad `PATH` (and with `--strict`, on any issue);
`--json` emits `{path, kind, summary, files}` with each table's
source, line range, headers, alignments, rows, and issues.

### Extract Markdown image references

```bash
skillpack images skills/my-skill            # every Markdown file in a skill
skillpack images ./skills                   # every skill in a library
skillpack images skills/my-skill/SKILL.md   # one Markdown file
skillpack images ./skills --strict          # exit 1 if any image is defective
skillpack images ./skills --json            # machine-readable report
skillpack images ./skills -o images.txt     # write the report to a file
# ./skills (library): 12 file(s), 3 image(s), 2 local, 1 remote, 1 issue(s)
# alpha/SKILL.md — 2 image(s)
#   line 9: ![Flow diagram](img/flow.png) — local, 4213 byte(s)
#   line 14: ![](https://example.com/banner.png) — remote
#     issue line 14: alt text is empty
```

`links` inventories links and images together; `images` is the close
look at the pictures alone. Every inline (`![alt](src "title")`,
including `<src with spaces>`), reference-style (`![alt][label]`,
collapsed, and shortcut when a definition exists; first definition
wins), and HTML `<img>` reference in every Markdown file under a
skill folder or library (or one single `.md` file) is extracted with
alt text, source, title, and local/remote classification; frontmatter,
fenced code, code spans, and HTML comments are skipped, and remote
images are never fetched. Defects are reported with line numbers, not
dropped: missing/empty/generic alt text, alt text that just repeats
the file name, empty or unresolved sources, unsupported schemes,
non-image `data:` URIs, broken local paths (resolved relative to the
referencing file, URL-decoded), local paths that are folders or have
a non-image extension, and images reached through a symlink — and
`--strict` exits 1 when any issue exists, for CI. Symlinks are never
followed and caches are excluded. A file that cannot be read as UTF-8
is reported as an error on that file without stopping the rest.
Without `-o` nothing is written; `-o FILE` writes the report (or the
`--json` report) atomically — temporary file, then rename, keeping an
existing file's permissions, refusing a symlinked destination. Exit
code: 0 normally, 1 on a read error or a bad `PATH` (and with
`--strict`, on any issue); `--json` emits `{path, kind, summary,
files}` with each image's source, line, alt, src, title, style,
kind, existence, size, and issues.

### Inventory work markers (TODO/FIXME/…)

```bash
skillpack todos skills/my-skill            # every Markdown file in a skill
skillpack todos ./skills                   # every skill in a library
skillpack todos skills/my-skill/SKILL.md   # one Markdown file
skillpack todos ./skills --strict          # exit 1 if any TODO/FIXME remains
skillpack todos ./skills --json            # machine-readable report
skillpack todos ./skills -o todos.txt      # write the report to a file
# ./skills (library): 12 file(s), 3 marker(s), 2 actionable, 0 error(s)
# alpha/SKILL.md — 2 marker(s)
#   alpha/SKILL.md:9: TODO (prose): write the worked example
#   alpha/SKILL.md:14: FIXME(alice) (comment): the link below is stale
```

`lint` warns that placeholder text was left behind; `todos` is the
dedicated inventory behind that warning. Every `TODO`, `FIXME`,
`XXX`, `HACK`, and `NOTE` marker in every Markdown file under a
skill folder or library (or one single `.md` file) is listed with
its file, line, column, kind, optional owner (`TODO(alice): …`),
the text that follows it, and its context. Markers are uppercase
only, so ordinary prose ("note that …") and identifiers (`TODOS`,
`my_TODO`) do not match, and several markers on one line are each
listed. Nothing that can hold real unfinished work is skipped:
frontmatter (the scaffold `description: TODO: …`), fenced code
blocks, and HTML comments (`<!-- TODO: … -->`) are all scanned and
tagged `frontmatter`/`code`/`comment`, the rest `prose`; the one
exclusion is an inline code span in prose, where writing `` `TODO` ``
is a mention, not a work item. `TODO` and `FIXME` are actionable:
`--strict` exits 1 when any of them is found, for CI, while
`XXX`/`HACK`/`NOTE` are reported but never fail it alone. Symlinks
are never followed and caches are excluded. A file that cannot be
read as UTF-8 is reported as an error on that file without stopping
the rest. Without `-o` nothing is written; `-o FILE` writes the
report (or the `--json` report) atomically — temporary file, then
rename, keeping an existing file's permissions, refusing a
symlinked destination and refusing to overwrite any scanned source
file. Exit code: 0 normally, 1 on a read error or a bad `PATH` (and
with `--strict`, on any `TODO`/`FIXME`); `--json` emits
`{path, kind, summary, files}` with each marker's source, line,
column, kind, text, owner, context, and actionable flag.

### Verify internal anchor links

```bash
skillpack anchors skills/my-skill            # every Markdown file in a skill
skillpack anchors ./skills                   # every skill in a library
skillpack anchors skills/my-skill/SKILL.md   # one Markdown file
skillpack anchors ./skills --strict          # exit 1 if any anchor issue exists
skillpack anchors ./skills --json            # machine-readable report
skillpack anchors ./skills -o anchors.txt    # write the report to a file
# ./skills (library): 12 file(s), 40 heading(s), 9 anchor link(s), 1 broken, 1 duplicate heading(s), 2 issue(s), 0 error(s)
# alpha/SKILL.md — 3 heading(s), 2 anchor link(s), 1 issue(s)
#   #workflow — 'Workflow' (level 2, line 9), 1 reference(s)
#   alpha/SKILL.md:11: [steps](#workflow) — ok
#   alpha/SKILL.md:13: [setup](#set-up) — broken (did you mean #setup?)
```

`links` inventories every link as one list; `anchors` is the close
look at the fragment links alone. Every `#heading-slug` link in
every Markdown file under a skill folder or library (or one single
`.md` file) is checked against the headings it should land on,
using GitHub's slug rules exactly as in `toc`: lowercase,
punctuation stripped (hyphens and underscores kept), spaces become
hyphens, and a heading whose slug repeats an earlier one is
suffixed `-1`, `-2`, … in document order. Repeated slugs are
reported as duplicate headings, because `#workflow` silently lands
on the first twin; a heading of pure punctuation slugs to the empty
string and cannot be linked to at all. Inline
(`[text](#slug)`, `[text](other.md#slug)`), reference-style
(`[text][label]`, collapsed, shortcut), and HTML `<a href="#slug">`
spellings are all checked, explicit HTML `id`/`name` anchors count
as valid targets, and cross-file links are checked against the
target file's headings whether or not it is in the scanned tree.
Fragment matching is case-sensitive, as in a browser, and a broken
fragment carries a did-you-mean suggestion when a close anchor
exists; each heading counts the links landing on it. Issues cover
broken fragments, duplicate and unanchorable headings, bare `#`
links, missing/unreadable/symlinked target files, and unresolved or
duplicate reference definitions; external, site-root, non-Markdown,
image, and footnote links are ignored. Frontmatter, fenced code,
inline code spans, and HTML comments are skipped. Symlinks are
never followed and caches are excluded. A file that cannot be read
as UTF-8 is reported as an error on that file without stopping the
rest. Without `-o` nothing is written; `-o FILE` writes the report
(or the `--json` report) atomically — temporary file, then rename,
keeping an existing file's permissions, refusing a symlinked
destination and refusing to overwrite any scanned source file. Exit
code: 0 normally, 1 on a read error or a bad `PATH` (and with
`--strict`, on any issue); `--json` emits `{path, kind, summary,
files}` with each file's headings, explicit anchors, links (source,
line, column, text, target, fragment, target file, style, status,
suggestion), and issues.

### Check Markdown footnotes

```bash
skillpack footnotes skills/my-skill            # every Markdown file in a skill
skillpack footnotes ./skills                   # every skill in a library
skillpack footnotes skills/my-skill/SKILL.md   # one Markdown file
skillpack footnotes ./skills --strict          # exit 1 if any footnote issue exists
skillpack footnotes ./skills --json            # machine-readable report
skillpack footnotes ./skills -o footnotes.txt  # write the report to a file
# ./skills (library): 12 file(s), 4 reference(s), 3 definition(s), 1 undefined, 1 unused, 2 issue(s), 0 error(s)
# alpha/SKILL.md — 3 reference(s), 2 definition(s), 1 issue(s)
#   [^1] — definition line 9, 2 reference(s), rendered as 1: 'The source.'
#   alpha/SKILL.md:7: [^gone] — undefined (did you mean [^note]?)
```

`links` and `anchors` ignore footnote references — they are not
links — so `footnotes` is the close look at them alone. Every
`[^label]` reference in every Markdown file under a skill folder
or library (or one single `.md` file) is checked against that
file's own `[^label]: text` definitions; footnotes never cross
files. Definitions may continue on lines indented four spaces,
blank lines between paragraphs included, and a reference inside a
definition's own text counts — a note may cite another note.
Labels match case-insensitively, the first definition of a label
wins, and each referenced definition is numbered by the order its
label is first referenced, which is the number a renderer shows
regardless of the label written. Issues cover references with no
definition (with a did-you-mean suggestion when a close label is
defined), definitions nothing references, duplicate definitions,
empty definitions, and empty or whitespace-bearing labels, which
renderers do not recognise as footnotes at all. Frontmatter,
fenced code, inline code spans, and HTML comments are skipped.
Symlinks are never followed and caches are excluded. A file that
cannot be read as UTF-8 is reported as an error on that file
without stopping the rest. Without `-o` nothing is written;
`-o FILE` writes the report (or the `--json` report) atomically —
temporary file, then rename, keeping an existing file's
permissions, refusing a symlinked destination and refusing to
overwrite any scanned source file. Exit code: 0 normally, 1 on a
read error or a bad `PATH` (and with `--strict`, on any issue);
`--json` emits `{path, kind, summary, files}` with each file's
references (source, label, line, column, status, rendered number,
suggestion), definitions (source, label, line range, text, words,
reference count, rendered number, duplicate/used flags), and
issues.

### Check Markdown heading hierarchy

```bash
skillpack headings skills/my-skill            # every Markdown file in a skill
skillpack headings ./skills                   # every skill in a library
skillpack headings skills/my-skill/SKILL.md   # one Markdown file
skillpack headings ./skills --strict          # exit 1 if any heading issue exists
skillpack headings ./skills --json            # machine-readable report
skillpack headings ./skills -o headings.txt   # write the report to a file
# ./skills (library): 12 file(s), 40 heading(s), 12 h1(s), 1 skipped level(s), 1 multiple h1(s), 0 empty, 2 issue(s), 0 error(s)
# alpha/SKILL.md — 4 heading(s), 2 issue(s)
#   H1 'Alpha' (line 5, atx)
#       H3 'Deep dive' (line 9, atx) [skipped level]
#   H1 'Again' (line 15, setext) [multiple h1]
```

`toc` lists headings, `outline` measures the sections under
them, and `anchors` checks links against them; `headings` checks
the hierarchy itself. Every heading in every Markdown file under
a skill folder or library (or one single `.md` file) is listed
indented by level — ATX (`#` … `######`, closing hashes
stripped) and single-line Setext (`===`/`---` underlines), inline
formatting reduced to plain text, empty headings included.
Issues cover deepening by more than one level from the previous
heading (h1 straight to h3), a second or later h1 in one file,
and an empty heading. Jumping back up any number of levels is
fine, and the first heading sets the starting level, so a
fragment file beginning at h2 is not faulted for it; hierarchy
never nests across files. Frontmatter, fenced code blocks, and
HTML comments are skipped. Symlinks are never followed and
caches are excluded. A file that cannot be read as UTF-8 is
reported as an error on that file without stopping the rest.
Without `-o` nothing is written; `-o FILE` writes the report (or
the `--json` report) atomically — temporary file, then rename,
keeping an existing file's permissions, refusing a symlinked
destination and refusing to overwrite any scanned source file.
Exit code: 0 normally, 1 on a read error or a bad `PATH` (and
with `--strict`, on any issue); `--json` emits `{path, kind,
summary, files}` with each file's headings (source, line, level,
text, ATX/Setext style, words, empty flag) and issues, the
summary counting files, headings, empty headings, skipped
levels, multiple h1s, files without headings, files with
issues, issues, and errors, plus per-level and per-style counts.

### Check Markdown lists

```bash
skillpack lists skills/my-skill            # every Markdown file in a skill
skillpack lists ./skills                   # every skill in a library
skillpack lists skills/my-skill/SKILL.md   # one Markdown file
skillpack lists ./skills --strict          # exit 1 if any list issue exists
skillpack lists ./skills --json            # machine-readable report
skillpack lists ./skills -o lists.txt      # write the report to a file
# ./skills (library): 12 file(s), 90 item(s), 70 bullet, 20 ordered, 15 task, 1 empty, 3 issue(s), 0 error(s)
# alpha/SKILL.md — 5 item(s), 3 issue(s)
#   - 'First step' (line 7)
#   * 'Second step' (line 8) [mixed marker]
#   1. 'Do this' (line 10)
#   3. 'Then this' (line 11) [numbering break]
```

`headings` checks the heading hierarchy and `outline` measures
sections; `lists` checks the lists inside — the steps and
checklists most instructions are made of. Every bullet (`-`,
`*`, `+`) and ordered (`1.`, `1)`) item in every Markdown file
under a skill folder or library (or one single `.md` file) is
listed indented by depth. A list continues across blank lines,
continuation lines, and nested items, and ends at a heading, a
thematic break, two blank lines, or an unindented paragraph
after a blank line; changing the ordered delimiter or switching
between bullet and ordered at one indent starts a new list.
Issues cover an item with no text (including a bare checkbox),
an ordered numbering break measured from each list's own start
number (`3.`/`4.`/`5.` is sound, and one slip is one issue, not
a cascade), bullet markers mixed at the same indent in one file
(different indents may use different markers), and task-list
checkbox defects: `[ ]`/`[]` (to do) and `[x]`/`[X]` (done) are
valid, `[y]`, `[xx]`, `[  ]`, and `[x]run` into its text are
not, and a bracketed link or citation is item text, not a
checkbox. Frontmatter, fenced and indented code, blockquotes,
thematic breaks, and HTML comments are skipped. Symlinks are
never followed and caches are excluded. A file that cannot be
read as UTF-8 is reported as an error on that file without
stopping the rest. Without `-o` nothing is written; `-o FILE`
writes the report (or the `--json` report) atomically —
temporary file, then rename, keeping an existing file's
permissions, refusing a symlinked destination and refusing to
overwrite any scanned source file. Exit code: 0 normally, 1 on a
read error or a bad `PATH` (and with `--strict`, on any issue);
`--json` emits `{path, kind, summary, files}` with each file's
items (source, line, indent, depth, kind, marker, number, text,
words, empty flag, task state) and issues, the summary counting
files, items, bullet/ordered/task items, empty items, numbering
breaks, mixed markers, bad checkboxes, files without lists,
files with issues, issues, and errors.

### Check Markdown blockquotes

```bash
skillpack blockquotes skills/my-skill            # every Markdown file in a skill
skillpack blockquotes ./skills                   # every skill in a library
skillpack blockquotes skills/my-skill/SKILL.md   # one Markdown file
skillpack blockquotes ./skills --strict          # exit 1 if any blockquote issue exists
skillpack blockquotes ./skills --json            # machine-readable report
skillpack blockquotes ./skills -o quotes.txt     # write the report to a file
# ./skills (library): 12 file(s), 9 blockquote(s), 30 quoted line(s), 1 nested, 2 alert(s), 1 empty, 3 issue(s), 0 error(s)
# alpha/SKILL.md — 3 blockquote(s), 3 issue(s)
#   lines 9-11 depth 1 'Say exactly this.' [alert: NOTE]
#   lines 13-13 depth 1 '' [empty]
#   lines 15-16 depth 3 'Deep quote' [depth jump]
```

`lists` checks the steps inside a skill and `headings` the
hierarchy above them; `blockquotes` checks the quoted
material — the example prompts, lock templates, and callouts
that show exact wording. Every blockquote in every Markdown
file under a skill folder or library (or one single `.md`
file) is listed with its line range, depth, and text. A quote
is a run of quoted lines (up to three leading spaces, one `>`
marker per nesting level, `> >` and `>>` alike); a plain
paragraph line straight after quoted text is a lazy
continuation and belongs to the quote, a quoted blank line
keeps a multi-paragraph quote together, and a blank line,
heading, or list ends it. A GitHub alert (`[!NOTE]`, `[!TIP]`,
`[!IMPORTANT]`, `[!WARNING]`, or `[!CAUTION]` alone on the
first quoted line at depth 1) is recognised and named on its
quote. Issues cover a quote with no text (including an alert
marker with no body), a nesting depth jump (starting at
`>>`, or `>` straight to `>>>`; coming back up any number of
levels is fine), a marker run into its text (`>text`; compact
nesting such as `>> text` is fine, only the innermost marker
is checked), an alert marker GitHub does not recognise
(`[!FOO]`, or a lowercase `[!note]`), and a recognised alert
marker where GitHub will not honour it (not alone on the
first quoted line, or nested). Frontmatter, fenced and
indented code, and HTML comments are skipped. Symlinks are
never followed and caches are excluded. A file that cannot
be read as UTF-8 is reported as an error on that file
without stopping the rest. Without `-o` nothing is written;
`-o FILE` writes the report (or the `--json` report)
atomically — temporary file, then rename, keeping an
existing file's permissions, refusing a symlinked
destination and refusing to overwrite any scanned source
file. Exit code: 0 normally, 1 on a read error or a bad
`PATH` (and with `--strict`, on any issue); `--json` emits
`{path, kind, summary, files}` with each file's blockquotes
(source, start/end lines, depth, quoted lines, text, words,
empty flag, alert type) and issues, the summary counting
files, blockquotes, quoted lines, nested quotes, alerts,
empty quotes, depth jumps, missing spaces, unknown alerts,
misplaced alerts, files without blockquotes, files with
issues, issues, and errors.

### Check Markdown emphasis

```bash
skillpack emphasis skills/my-skill            # every Markdown file in a skill
skillpack emphasis ./skills                   # every skill in a library
skillpack emphasis skills/my-skill/SKILL.md   # one Markdown file
skillpack emphasis ./skills --strict          # exit 1 if any emphasis issue exists
skillpack emphasis ./skills --json            # machine-readable report
skillpack emphasis ./skills -o emphasis.txt   # write the report to a file
# ./skills (library): 12 file(s), 40 span(s), 30 bold, 9 italic, 0 bold+italic, 1 strikethrough, 1 empty, 2 issue(s), 0 error(s)
# alpha/SKILL.md — 3 span(s), 1 issue(s)
#   line 9 ** 'Never skip this' [bold]
#   line 11 * 'carefully' [italic]
#   line 13 ** '' [bold] [empty]
```

`blockquotes` checks the quoted material and `lists` the
steps; `emphasis` checks the bolded warnings and italicised
terms inside the prose, where one stray `**` quietly bolds
the rest of a skill. Every span in every Markdown file under
a skill folder or library (or one single `.md` file) is
listed with its line range, marker, kind, and text: spans
are `*italic*`, `**bold**`, `***bold italic***` (and the
`_`/`__`/`___` spellings), and `~~strikethrough~~`, with
nesting as renderers treat it. Issues cover a marker that
never pairs up (an unclosed `**bold`, or a stray `word**`),
empty emphasis (`****`, `** **`, `* *`, `~~ ~~`), and a span
crossing a blank line. Markdown's flanking rules keep
ordinary prose clean: `2 * 3` and a `*` bullet are not
emphasis, `snake_case` names are literal, an underscore run
standing alone is a template fill-in blank (`______`,
`<___>`, `v___`), and a single `~` is literal. Frontmatter,
fenced code blocks, same-line code spans, HTML comments,
and escaped markers are skipped. Symlinks are never
followed and caches are excluded. A file that cannot be
read as UTF-8 is reported as an error on that file without
stopping the rest. Without `-o` nothing is written;
`-o FILE` writes the report (or the `--json` report)
atomically — temporary file, then rename, keeping an
existing file's permissions, refusing a symlinked
destination and refusing to overwrite any scanned source
file. Exit code: 0 normally, 1 on a read error or a bad
`PATH` (and with `--strict`, on any issue); `--json` emits
`{path, kind, summary, files}` with each file's spans
(source, line/end line, column, marker, kind, text, words,
empty flag) and issues, the summary counting files, spans,
bold, italic, bold+italic, strikethrough, empty, unbalanced,
blank-line spans, files without emphasis, files with
issues, issues, and errors.

### Check Markdown inline code

```bash
skillpack inline-code skills/my-skill            # every Markdown file in a skill
skillpack inline-code ./skills                   # every skill in a library
skillpack inline-code skills/my-skill/SKILL.md   # one Markdown file
skillpack inline-code ./skills --strict          # exit 1 if any inline-code issue exists
skillpack inline-code ./skills --json            # machine-readable report
skillpack inline-code ./skills -o inline-code.txt   # write the report to a file
# ./skills (library): 12 file(s), 40 span(s), 38 single, 2 double, 0 longer, 1 empty, 2 issue(s), 0 error(s)
# alpha/SKILL.md — 3 span(s), 1 issue(s)
#   line 9 ` 'skillpack validate' [single]
#   line 11 `` '`tick`' [double]
#   line 13 ` '' [single] [empty]
```

`codeblocks` extracts the fenced blocks; `inline-code`
checks the code inside the prose — the commands and file
names a reader copies, where one stray backtick quietly
turns the rest of a paragraph into monospace. Every span in
every Markdown file under a skill folder or library (or one
single `.md` file) is listed with its line range, column,
backtick count, kind (single, double, or longer), and text.
Pairing follows Markdown's own rule: a run of backticks
closes only on a run of exactly the same length, so a double
span can hold a single tick, and the text is normalised as
renderers show it (line breaks become spaces, one padding
space stripped from each end when both ends are padded).
Issues cover a backtick run that never pairs up, an empty
code span (`` ` ` ``), and a span crossing a blank line.
Frontmatter, fenced code blocks, HTML comments, and escaped
backticks are skipped, while a comment shown as inline code
stays text. Symlinks are never followed and caches are
excluded. A file that cannot be read as UTF-8 is reported
as an error on that file without stopping the rest. Without
`-o` nothing is written; `-o FILE` writes the report (or
the `--json` report) atomically — temporary file, then
rename, keeping an existing file's permissions, refusing a
symlinked destination and refusing to overwrite any scanned
source file. Exit code: 0 normally, 1 on a read error or a
bad `PATH` (and with `--strict`, on any issue); `--json`
emits `{path, kind, summary, files}` with each file's spans
(source, line/end line, column, ticks, kind, text, chars,
empty flag) and issues, the summary counting files, spans,
single, double, longer, empty, unbalanced, blank-line
spans, files without code, files with issues, issues, and
errors.

### Check Markdown/HTML entities

```bash
skillpack entities skills/my-skill            # every Markdown file in a skill
skillpack entities ./skills                   # every skill in a library
skillpack entities skills/my-skill/SKILL.md   # one Markdown file
skillpack entities ./skills --strict          # exit 1 if any entity issue exists
skillpack entities ./skills --json            # machine-readable report
skillpack entities ./skills -o entities.txt   # write the report to a file
# ./skills (library): 12 file(s), 40 entities, 30 named, 6 numeric, 4 hex, 38 valid, 2 issue(s), 0 error(s)
# alpha/SKILL.md — 3 entities, 1 issue(s)
#   line 9 &amp; '&' [named]
#   line 11 &#169; '©' [numeric]
#   line 13 &foo; '' [named] [invalid]
```

`inline-code` checks the code inside the prose; `entities`
checks the `&amp;`, `&mdash;`, and `&#169;` spellings a
writer uses for characters Markdown or HTML would otherwise
swallow, where one typo renders literally for every reader.
Every entity in every Markdown file under a skill folder or
library (or one single `.md` file) is listed with its line,
column, kind (named, numeric, or hex), text as written, and
the character it decodes to. Issues cover an unknown named
entity (`&foo;`, or a case slip such as `&Amp;`, with a
did-you-mean hint), a malformed numeric or hex entity
(`&#;`, `&#xZZ;`, `&#12a;`, `&123;` with its `#` missing,
an empty `&;`, or a code point that cannot stand: zero, a
surrogate, a control character, a noncharacter, or past
U+10FFFF), a
missing semicolon where one was clearly intended (`&copy`
before a space, `&copy2026`, `&#169`, `&#xA9`), and a bare
ampersand that should be `&amp;` (`Tom & Jerry`, `fish
&chips`). Ordinary prose stays clean: an ampersand inside a
word is an abbreviation (`M&E`, `R&D`), a query string
(`?a=1&b=2`) in a link destination, an autolink, a bare
URL, a reference definition, or an `href`/`src` attribute
is a URL, `&&` is an operator, and a single letter after
`&` (`&D`) is left alone. Frontmatter, fenced code blocks,
inline code, HTML comments, and backslash-escaped
ampersands are skipped, while a comment shown as inline
code stays text. Symlinks are never followed and caches are
excluded. A file that cannot be read as UTF-8 is reported
as an error on that file without stopping the rest. Without
`-o` nothing is written; `-o FILE` writes the report (or
the `--json` report) atomically — temporary file, then
rename, keeping an existing file's permissions, refusing a
symlinked destination and refusing to overwrite any scanned
source file. Exit code: 0 normally, 1 on a read error or a
bad `PATH` (and with `--strict`, on any issue); `--json`
emits `{path, kind, summary, files}` with each file's
entities (source, line, column, text, name, kind, decoded
character, code point, valid flag) and issues, the summary
counting files, entities, named, numeric, hex, valid,
unknown, malformed, missing semicolons, bare ampersands,
files without entities, files with issues, issues, and
errors.

### Check Markdown strikethrough

```bash
skillpack strikethrough skills/my-skill            # every Markdown file in a skill
skillpack strikethrough ./skills                   # every skill in a library
skillpack strikethrough skills/my-skill/SKILL.md   # one Markdown file
skillpack strikethrough ./skills --strict          # exit 1 if any strikethrough issue exists
skillpack strikethrough ./skills --json            # machine-readable report
skillpack strikethrough ./skills -o struck.txt     # write the report to a file
# ./skills (library): 12 file(s), 5 span(s), 3 double, 1 single, 0 longer, 1 empty, 3 issue(s), 0 error(s)
# alpha/SKILL.md — 5 span(s), 3 issue(s)
#   line 9 ~~ 'old way' [double]
#   line 11 ~ 'older way' [single]
#   line 13 ~~ '' [double] [empty]
```

`emphasis` counts `~~old way~~` as one kind among many;
`strikethrough` looks closely at the struck text itself —
the superseded instruction a writer crossed out instead of
deleting, where one missing tilde leaves the old step
standing as if it were current. Every span in every
Markdown file under a skill folder or library (or one
single `.md` file) is listed with its line range, column,
marker, kind (single, double, or longer), and text, with
nesting and intraword spans (`un~~struck~~done`) read as
renderers treat them. Issues cover a marker that never
pairs up (`~~old` with no close, or a stray `old~~`), an
empty span (`~~~~` standing alone, `~~ ~~`), a span
crossing a blank line, markers with a space against the
text (`~~ old~~`, `~~old ~~`, `~~ old ~~` — strict
renderers leave those tildes standing), a marker run
longer than `~~` (`~~~old~~~` inline), and a paired single
tilde hugging a word on one line (`~old~` — some renderers
strike it, some show a subscript, some leave the tildes
standing, so `~~old~~` is the spelling that travels).
Ordinary tildes stay clean: an approximation (`~10s`,
`~5 to ~10`), a range (`5~10`), a home path (`~/bin`), an
intraword subscript (`H~2~O`), and a `~~~` fence are not
strikethrough. Frontmatter, fenced code blocks, inline
code (code inside a struck span stays part of its text),
HTML comments, link destinations and other URLs, and
backslash-escaped tildes are skipped, while a comment shown
as inline code stays text. Symlinks are never followed and
caches are excluded. A file that cannot be read as UTF-8
is reported as an error on that file without stopping the
rest. Without `-o` nothing is written; `-o FILE` writes
the report (or the `--json` report) atomically — temporary
file, then rename, keeping an existing file's permissions,
refusing a symlinked destination and refusing to overwrite
any scanned source file. Exit code: 0 normally, 1 on a read
error or a bad `PATH` (and with `--strict`, on any issue);
`--json` emits `{path, kind, summary, files}` with each
file's spans (source, line/end line, column, marker, kind,
text, words, empty flag) and issues, the summary counting
files, spans, single, double, longer, empty, unbalanced,
blank-line spans, spaced, single-tilde, overlong markers,
files without strikethrough, files with issues, issues,
and errors.

### Check Markdown autolinks

```bash
skillpack autolinks skills/my-skill            # every Markdown file in a skill
skillpack autolinks ./skills                   # every skill in a library
skillpack autolinks skills/my-skill/SKILL.md   # one Markdown file
skillpack autolinks ./skills --strict          # exit 1 if any autolink issue exists
skillpack autolinks ./skills --json            # machine-readable report
skillpack autolinks ./skills -o links.txt      # write the report to a file
# ./skills (library): 12 file(s), 5 autolink(s), 2 uri, 1 email, 1 bare-url, 1 bare-email, 0 empty, 3 issue(s), 0 error(s)
# alpha/SKILL.md — 5 autolink(s), 3 issue(s)
#   line 9 '<https://example.com>' [uri]
#   line 11 '<name@example.com>' [email]
#   line 13 'https://example.com' [bare-url] [not linked]
```

`links` inventories every link; `autolinks` looks closely
at the one spelling a writer types from memory —
`<https://…>`, `<name@example.com>` — where one slip
leaves literal angle brackets standing for every reader,
while a bare `https://…` or `name@example.com` in prose
only becomes a link in some renderers. Every entry in
every Markdown file under a skill folder or library (or
one single `.md` file) is listed with its line, column,
text as written, kind (uri, email, bare-url, bare-email,
or empty), target, and whether it is a well-formed
spelling. Issues cover an empty pair of brackets (`<>`),
a malformed angle autolink (a missing scheme
`<example.com>` or `<www.example.com>`, a space inside
`<https://example.com/a b>`, a missing closing bracket, a
scheme with no address after it), an invalid email
autolink (`<name@example>`, `<name@>`,
`<na..me@example.com>`, a space around the `@`,
`<mailto:not-an-email>`), a bare URL in prose
(`https://example.com`, `www.example.com`,
`mailto:name@example.com`), and a bare email address in
prose, each with the portable spelling to write instead.
Ordinary angle brackets stay clean: a template
placeholder (`<character name>`, `<age, build, hair>`,
`<file/path>`), a comparison (`a < b`, `<3s`), a generic
(`List<String>`), an HTML tag and its attributes, and a
bare domain with no `www.` are not autolinks, and
existing proper links and images, reference links and
definitions, and a shortcut reference whose text is the
address itself are never flagged. Frontmatter, fenced
code blocks, inline code, HTML comments, and
backslash-escaped brackets are skipped, while a comment
shown as inline code stays text. Symlinks are never
followed and caches are excluded. A file that cannot be
read as UTF-8 is reported as an error on that file
without stopping the rest. Without `-o` nothing is
written; `-o FILE` writes the report (or the `--json`
report) atomically — temporary file, then rename, keeping
an existing file's permissions, refusing a symlinked
destination and refusing to overwrite any scanned source
file. Exit code: 0 normally, 1 on a read error or a bad
`PATH` (and with `--strict`, on any issue); `--json`
emits `{path, kind, summary, files}` with each file's
autolinks (source, line, column, text, kind, target,
valid flag) and issues, the summary counting files,
autolinks, uri, email, bare URLs, bare emails, empty,
valid, malformed, invalid emails, files without
autolinks, files with issues, issues, and errors.

### Check Markdown math

```bash
skillpack math skills/my-skill            # every Markdown file in a skill
skillpack math ./skills                   # every skill in a library
skillpack math skills/my-skill/SKILL.md   # one Markdown file
skillpack math ./skills --strict          # exit 1 if any math issue exists
skillpack math ./skills --json            # machine-readable report
skillpack math ./skills -o math.txt       # write the report to a file
# ./skills (library): 12 file(s), 5 span(s), 3 inline, 2 display, 0 longer, 1 empty, 3 issue(s), 0 error(s)
# alpha/SKILL.md — 5 span(s), 3 issue(s)
#   line 9 $ 'x + y' [inline]
#   lines 11-13 $$ 'x^2' [display]
#   line 15 $ '' [inline] [empty]
```

`math` looks closely at the formulas in the prose — inline
`$x + y$` and display `$$x^2$$` — where one missing dollar
turns the rest of a paragraph into an equation or leaves
the dollars standing as literal text. Every span in every
Markdown file under a skill folder or library (or one
single `.md` file) is listed with its line range, column,
delimiter, kind (inline, display, or longer), and text.
Inline math may wrap across a line break inside its
paragraph and display math may run over many lines, blank
lines included. Issues cover an unbalanced delimiter
(`$$x + y` with no closing `$$`, `$x + y` with no closing
`$`, or a stray `x + y$`), an empty span (`$$$$`, `$$ $$`,
`$ $`), an inline span crossing a blank line, spaces just
inside inline delimiters (`$ x + y$`, `$x + y $` — strict
renderers leave those dollars standing, while display math
may be padded), and a delimiter run longer than `$$`
(`$$$x$$$`; `$$$$` standing alone is an empty display
span). Plain currency stays clean, by a stated rule: a
closing `$` immediately followed by a digit never closes
inline math, so `$5 and $10`, `$5-$10`, and `from $5 to
$10` are amounts; a lone amount (`$5`, `$5.00`, `$1,000`,
`$5k`, `$5 million`) is money; and a digit-led dollar whose
would-be span is an amount followed by prose (`$5 and
$x$`) is money while the second pair is math. A tight
digit-led span is a formula, because currency needs no
closing dollar: `$5$`, `$2x + 1$`, and `$3.14$` are math,
and a spaced digit-led expression (`$ 2 + 2 $`) is spaced
math. Variable mentions (`$HOME and $PATH`, `$name and
$other`, `$HOME/bin`), a lone `$` sign in prose, and an
amount with the sign after it (`5$`) are not math.
Frontmatter, fenced code blocks, inline code, HTML
comments, link destinations and other URLs, and
backslash-escaped dollars (`\$5`, and `\$` inside a
formula) are skipped, while a comment shown as inline code
stays text. Symlinks are never followed and caches are
excluded. A file that cannot be read as UTF-8 is reported
as an error on that file without stopping the rest.
Without `-o` nothing is written; `-o FILE` writes the
report (or the `--json` report) atomically — temporary
file, then rename, keeping an existing file's permissions,
refusing a symlinked destination and refusing to overwrite
any scanned source file. Exit code: 0 normally, 1 on a read
error or a bad `PATH` (and with `--strict`, on any issue);
`--json` emits `{path, kind, summary, files}` with each
file's spans (source, line/end line, column, delimiter,
kind, text, chars, empty flag) and issues, the summary
counting files, spans, inline, display, longer, empty,
unbalanced, blank-line spans, spaced, overlong delimiters,
files without math, files with issues, issues, and errors.

### Check Markdown highlights

```bash
skillpack highlights skills/my-skill            # every Markdown file in a skill
skillpack highlights ./skills                   # every skill in a library
skillpack highlights skills/my-skill/SKILL.md   # one Markdown file
skillpack highlights ./skills --strict          # exit 1 if any highlight issue exists
skillpack highlights ./skills --json            # machine-readable report
skillpack highlights ./skills -o highlights.txt # write the report to a file
# ./skills (library): 12 file(s), 4 span(s), 3 double, 1 longer, 1 empty, 3 issue(s), 0 error(s)
# alpha/SKILL.md — 4 span(s), 3 issue(s)
#   line 9 == 'key point' [double]
#   line 11 == '' [double] [empty]
```

`highlights` looks closely at the marked text in the prose
— `==key point==` — where one missing equals sign leaves
the markers standing as literal text or pairs with a later
`==` and highlights half the paragraph. Every span in
every Markdown file under a skill folder or library (or
one single `.md` file) is listed with its line range,
column, marker, kind (double or longer), and text.
Nesting works as renderers treat it (`==outer ==inner==
outer==` is two spans), highlighted text may sit inside a
word (`un==marked==done`), and a span may wrap across a
line break inside its paragraph. Issues cover an
unbalanced marker (`==key point` with no close, or a stray
`key point==`), an empty span (`====` standing alone, or
`== ==`), a span crossing a blank line, markers with a
space against the text (`== key==`, `==key ==` — strict
renderers leave those equals signs standing), and a
marker run longer than `==` (`===key===`; `====` standing
alone is an empty span). A single `=` is always left
alone: an assignment or comparison (`x = 1`, `a = b`), a
setext heading underline (a line of nothing but equals
signs under a title), and any other lone equals sign
never pair up. Ordinary double equals stay clean too, by
a stated rule: an unpaired `==` with spaces on both sides
and a word before it on the line is a comparison (`a ==
b`, and the strict `a === b`), not a highlight missing
its close, and an operator spelling such as `!==`, `<==`,
or `==>` is code, not markup — while a spaced pair (`==
key ==`) is still a spaced highlight, because comparisons
need no closing marker. Frontmatter, fenced code blocks,
inline code, HTML comments, link destinations and other
URLs, and backslash-escaped equals signs (`\==not
marked\==`) are skipped, while a comment shown as inline
code stays text. Symlinks are never followed and caches
are excluded. A file that cannot be read as UTF-8 is
reported as an error on that file without stopping the
rest. Without `-o` nothing is written; `-o FILE` writes
the report (or the `--json` report) atomically — temporary
file, then rename, keeping an existing file's permissions,
refusing a symlinked destination and refusing to overwrite
any scanned source file. Exit code: 0 normally, 1 on a
read error or a bad `PATH` (and with `--strict`, on any
issue); `--json` emits `{path, kind, summary, files}` with
each file's spans (source, line/end line, column, marker,
kind, text, words, empty flag) and issues, the summary
counting files, spans, double, longer, empty, unbalanced,
blank-line spans, spaced, overlong markers, files without
highlights, files with issues, issues, and errors.

### Check Markdown superscripts

```bash
skillpack superscripts skills/my-skill            # every Markdown file in a skill
skillpack superscripts ./skills                   # every skill in a library
skillpack superscripts skills/my-skill/SKILL.md   # one Markdown file
skillpack superscripts ./skills --strict          # exit 1 if any superscript issue exists
skillpack superscripts ./skills --json            # machine-readable report
skillpack superscripts ./skills -o superscripts.txt # write the report to a file
# ./skills (library): 12 file(s), 4 span(s), 3 single, 1 longer, 1 empty, 3 issue(s), 0 error(s)
# alpha/SKILL.md — 4 span(s), 3 issue(s)
#   line 9 ^ '2' [single]
#   line 11 ^^ '' [longer] [empty]
```

`superscripts` looks closely at the raised text in the
prose — `x^2^`, `10^th^` — where one missing caret leaves
the marker standing as literal text or pairs with a later
`^` and raises half the paragraph. Every span in every
Markdown file under a skill folder or library (or one
single `.md` file) is listed with its line range, column,
marker, kind (single or longer), and text. Nesting works
as renderers treat it (`^outer ^inner^ outer^` is two
spans), raised text may sit inside a word
(`un^marked^done`), and a span may wrap across a line
break inside its paragraph. Issues cover an unbalanced
marker (`^2` with no close, or a stray `2^`), an empty
span (`^^` standing alone, or `^ ^`), a span crossing a
blank line, markers with a space against the text
(`^ 2^`, `^2 ^` — strict renderers leave those carets
standing), and a marker run longer than one caret
(`^^2^^`; `^^` standing alone is an empty span). Ordinary
carets stay clean by stated rules: an unpaired caret with
spaces on both sides is an operator or a pointer
(`a ^ b`, a lone `^` under a diagram), a caret between
two digits is exponent notation (`2^10`), and a footnote
label (`[^1]`, `[^1]:`) is footnote syntax — while a
spaced pair on one line (`^ 2 ^`) is still a spaced
superscript, because operators need no closing marker.
Frontmatter, fenced code blocks, inline code, HTML
comments and tags, link destinations and other URLs, and
backslash-escaped carets (`\^not raised\^`) are skipped,
while a comment shown as inline code stays text.
Symlinks are never followed and caches are excluded. A
file that cannot be read as UTF-8 is reported as an error
on that file without stopping the rest. Without `-o`
nothing is written; `-o FILE` writes the report (or the
`--json` report) atomically — temporary file, then
rename, keeping an existing file's permissions, refusing
a symlinked destination and refusing to overwrite any
scanned source file. Exit code: 0 normally, 1 on a read
error or a bad `PATH` (and with `--strict`, on any
issue); `--json` emits `{path, kind, summary, files}`
with each file's spans (source, line/end line, column,
marker, kind, text, words, empty flag) and issues, the
summary counting files, spans, single, longer, empty,
unbalanced, blank-line spans, spaced, overlong markers,
files without superscripts, files with issues, issues,
and errors.

### Check Markdown subscripts

```bash
skillpack subscripts skills/my-skill            # every Markdown file in a skill
skillpack subscripts ./skills                   # every skill in a library
skillpack subscripts skills/my-skill/SKILL.md   # one Markdown file
skillpack subscripts ./skills --strict          # exit 1 if any subscript issue exists
skillpack subscripts ./skills --json            # machine-readable report
skillpack subscripts ./skills -o subscripts.txt # write the report to a file
# ./skills (library): 12 file(s), 3 span(s), 2 single, 1 longer, 1 empty, 3 issue(s), 0 error(s)
# alpha/SKILL.md — 3 span(s), 3 issue(s)
#   line 9 ~ '2' [single]
#   line 11 ~~~ '' [longer] [empty]
```

`subscripts` looks closely at the lowered text in the
prose — `H~2~O`, `CO~2~` — where one missing tilde leaves
the marker standing as literal text or pairs with a later
`~` and lowers half the paragraph. Every span in every
Markdown file under a skill folder or library (or one
single `.md` file) is listed with its line range, column,
marker, kind (single or longer), and text. Nesting works
as renderers treat it (`~outer ~inner~ outer~` is two
spans), lowered text may sit inside a word (`H~2~O`), and
a span may wrap across a line break inside its paragraph.
Issues cover an unbalanced marker (`H~2` with no close,
or a stray `2~`), an empty span (`~ ~`, or a `~~~`
standing alone), a span crossing a blank line, markers
with a space against the text (`~ 2~`, `~2 ~` — strict
renderers leave those tildes standing), and a marker run
longer than one tilde (`~~~2~~~`). Exactly `~~` is
strikethrough, paired or lone, and is never counted here;
a run of three or more tildes is an overlong subscript
marker. Ordinary single tildes stay clean by stated
rules: an unpaired approximation (`~5`, `~ 5`, and two of
them on one line as in `~5 to ~10`), a range (`5~10`), a
home path (`~/bin`, `~user`), and a lone spaced tilde
(`a ~ b`) are not subscripts missing a close — while a
spaced pair around one token (`~ 2 ~`) is still a spaced
subscript, because approximations need no closing marker.
Frontmatter, fenced code blocks, inline code, HTML
comments and tags, link destinations and other URLs, and
backslash-escaped tildes (`\~not lowered\~`) are
skipped, while a comment shown as inline code stays text.
Symlinks are never followed and caches are excluded. A
file that cannot be read as UTF-8 is reported as an error
on that file without stopping the rest. Without `-o`
nothing is written; `-o FILE` writes the report (or the
`--json` report) atomically — temporary file, then
rename, keeping an existing file's permissions, refusing
a symlinked destination and refusing to overwrite any
scanned source file. Exit code: 0 normally, 1 on a read
error or a bad `PATH` (and with `--strict`, on any
issue); `--json` emits `{path, kind, summary, files}`
with each file's spans (source, line/end line, column,
marker, kind, text, words, empty flag) and issues, the
summary counting files, spans, single, longer, empty,
unbalanced, blank-line spans, spaced, overlong markers,
files without subscripts, files with issues, issues, and
errors.

### Check Markdown kbd keyboard keys

```bash
skillpack kbd skills/my-skill            # every Markdown file in a skill
skillpack kbd ./skills                   # every skill in a library
skillpack kbd skills/my-skill/SKILL.md   # one Markdown file
skillpack kbd ./skills --strict          # exit 1 if any kbd issue exists
skillpack kbd ./skills --json            # machine-readable report
skillpack kbd ./skills -o kbd.txt        # write the report to a file
# ./skills (library): 12 file(s), 3 span(s), 2 plain, 1 attributed, 1 empty, 3 issue(s), 0 error(s)
# alpha/SKILL.md — 3 span(s), 3 issue(s)
#   line 9 <kbd> 'Ctrl' [plain]
#   line 11 <kbd class="key"> '' [attributed] [empty]
```

`kbd` looks closely at the shortcut tags in the prose —
`<kbd>Ctrl</kbd>+<kbd>C</kbd>` — where one missing
`</kbd>` leaves the rest of the paragraph styled as a
key. Every span in every Markdown file under a skill
folder or library (or one single `.md` file) is listed
with its line range, column, opening tag as written,
kind (plain or attributed), attributes, and text. Tag
names are case-insensitive, as in HTML (`<KBD>` counts),
and well-formed attributes are allowed and recorded
(`<kbd class="key">`); a span may wrap across a line
break inside its paragraph, and markup inside a span
contributes its plain text. Issues cover an unbalanced
tag (`<kbd>Ctrl` with no close, or a stray `</kbd>`), an
empty span (`<kbd></kbd>`, `<kbd> </kbd>`), a span
crossing a blank line, a `<kbd>` nested inside another
`<kbd>` (one key per span keeps shortcuts portable),
content over 32 characters of plain text (a key name,
not a sentence), and malformed tags (self-closing
`<kbd/>`, a spaced `< kbd>`, ill-formed attributes such
as `<kbd class=>`, attributes on a closing tag, and a
tag that never ends with `>`). Frontmatter, fenced code
blocks, inline code, HTML comments, other HTML tags and
their attributes, link destinations and other URLs, and
backslash-escaped tags (`\<kbd>`) are skipped, while a
comment shown as inline code stays text. Symlinks are
never followed and caches are excluded. A file that
cannot be read as UTF-8 is reported as an error on that
file without stopping the rest. Without `-o` nothing is
written; `-o FILE` writes the report (or the `--json`
report) atomically — temporary file, then rename,
keeping an existing file's permissions, refusing a
symlinked destination and refusing to overwrite any
scanned source file. Exit code: 0 normally, 1 on a read
error or a bad `PATH` (and with `--strict`, on any
issue); `--json` emits `{path, kind, summary, files}`
with each file's spans (source, line/end line, column,
marker, kind, attributes, text, words, empty flag) and
issues, the summary counting files, spans, plain,
attributed, empty, unbalanced, blank-line spans, nested,
overlong, malformed, files without kbd spans, files with
issues, issues, and errors.

### Show one installed skill

```bash
skillpack show my-skill                 # configured skills directory
skillpack show my-skill --target ./skills --files   # + every file and size
skillpack show my-skill --body          # + the SKILL.md instruction body
skillpack show my-skill --json          # machine-readable report
# my-skill v1.2.0 by Ada
#   What the skill does and when to use it.
#   tags: video, budget
#   path: ~/.config/skills/my-skill
#   source: github:alice/pack/skills/my-skill (installed v1.0.0 at 2026-12-17T...)
#   validation: valid
#   files: 3 file(s) (2 supporting), 1234 bytes (1.2 KiB) total; SKILL.md 42 line(s), 300 word(s)
```

`list` names the skills, `stats` measures the library, and `inspect`
shows an archive; `show` is the close look at one installed skill —
description, version, author, and declared tags, the recorded lockfile
source with the
version and time it was installed at (or `unrecorded` for a skill with
no lockfile entry), validation status, total size and file count
(caches excluded, as in `stats`), and SKILL.md lines and words.
`--files` lists every file with its size, `SKILL.md` included, sorted
by relative path; `--body` prints the instruction body after the
frontmatter (the whole file when the frontmatter does not parse). An
invalid skill is still shown, with its errors and warnings listed —
inspecting a broken install is when the detail matters — and exits 0;
only a name that is not an installed skill (a path, a symlink, a
missing folder, a folder without `SKILL.md`) is an error, as with
`remove` and `rename`.

### Remove installed skills

```bash
skillpack remove my-skill               # folder + lockfile entry
skillpack remove old-one other-one      # several at once
skillpack remove my-skill --dry-run     # show, delete nothing
skillpack remove my-skill --json        # machine-readable report
# removed: my-skill (was from github:alice/pack/skills/my-skill)
```

`remove` deletes the installed folder and forgets its lockfile entry, so
`update` cannot resurrect it later. A leftover lockfile entry whose folder
was already deleted by hand is cleaned up the same way. Only a folder
directly inside the skills directory that contains a `SKILL.md` is ever
deleted — paths, symlinks, and unrelated folders are refused — but a broken
skill can still be removed, since that is exactly when removal is needed.

### Rename an installed skill

```bash
skillpack rename my-skill my-better-skill   # folder + SKILL.md name + lockfile
skillpack rename my-skill new-name --dry-run  # check and show, change nothing
skillpack rename my-skill new-name --json     # machine-readable report
# renamed: my-skill -> my-better-skill (from github:alice/pack/skills/my-skill)
```

Renaming by hand is three edits that must agree: the folder name, the
`name:` field in `SKILL.md` (validation requires them to match), and the
lockfile entry (so `update` keeps finding the recorded source). `rename`
does all three together — the rest of `SKILL.md` is preserved exactly,
quoting included, and the lockfile entry keeps its source, version, and
install time. The new name must be portable (lowercase letters, digits,
single hyphens, starting with a letter) and not already taken by a folder
or a lockfile entry; paths, symlinks, and folders without a `SKILL.md`
are refused, as with `remove`. An unrecorded skill renames fine and stays
unrecorded. If a step fails midway, the folder is rolled back.

### Health-check a skills directory

```bash
skillpack doctor ~/.config/skills        # default directory if omitted
skillpack doctor skills/ --json          # machine-readable report
skillpack doctor skills/ --strict        # warnings fail too (for CI)
# OK    video-captions v1.2.0
# FAIL  broken-one: name 'other' does not match folder name 'broken-one'
# doctor: 1/2 skills valid, 1 error(s), 0 warning(s) in skills
```

`validate` checks one skill; `doctor` checks the directory an assistant
actually loads from. It reports invalid skills, duplicate names,
identical descriptions (routers match on description, so duplicates are
unroutable), unfinished scaffold TODOs, stray files, broken symlinks,
and a missing or empty directory. Exit code is non-zero when there are
errors, so it drops into CI or a startup check.

### Audit a whole library (one release gate)

```bash
skillpack audit skills/                  # validate + doctor + lint together
skillpack audit skills/ --strict         # warnings fail too (CI)
skillpack audit skills/ --json           # machine-readable report
# OK    video-captions — 0 error(s), 0 warning(s)
# audit: grade A — 18/18 skills valid, 18 lint-clean, 0 error(s), 0 warning(s) in skills
```

`audit` runs validation, `doctor`, and `lint` over every skill in a
directory and gives one verdict per skill plus a library grade
(A clean, B warnings only, C some errors, D mostly broken). It is the
single command to gate a release on: recheck everything before
publishing, exit 0 only when the whole library is healthy.

### Graph how skills reference each other

```bash
skillpack graph skills/                  # configured directory if omitted
skillpack graph skills/ --strict         # cycles fail too (CI)
skillpack graph skills/ --json           # machine-readable report
# OK    streaming-editor -> vertical-framing (referenced by 7)
# OK    credit-saver -> - (referenced by 14)
# hubs: credit-saver (14)
# cycle: code-video -> style-presets -> code-video
# graph: 19 skill(s), 93 reference(s), 0 orphan(s), 7 cycle(s), 0 broken reference(s) in skills
```

Skills routinely tell the model to combine with a sibling skill;
`graph` makes that web visible, read-only: each skill's outgoing
references and referenced-by count, **orphans** (no references in
either direction — nothing points at them and they point at
nothing), **hubs** (the most-referenced skills everything leans
on), reference **cycles**, and **broken references**.

What counts as a reference is defined exactly, because prose is
full of words that happen to be skill names. The scanned text is
each skill's `SKILL.md` body (frontmatter is metadata and is not
scanned) plus its supporting `.md` files. A *distinctive* name —
one containing a hyphen, underscore, or digit, like
`credit-saver` — counts on any whole-token mention: plain text,
backticks, and relative links (`../credit-saver/`) all count,
while `my-credit-saver`, `credit-saver-extra`, and
`credit-saver.md` do not. A single-plain-word name (`studio`,
`pacing`) counts only as an explicit pointer — in backticks or as
a relative link — never as bare prose, since those words occur
naturally in instructions. Self-references are ignored.

Broken references are reported only where intent is unambiguous:
a markdown link to exactly a sibling skill folder
(`[text](../missing-skill/)` or `../missing-skill/SKILL.md`)
where no such skill exists. Backticked hyphenated names matching
no skill are deliberately not reported — in real libraries they
are usually style ids, flags, or file names, and flagging them
would be mostly false positives. A broken reference exits `1`.
Cycles are listed but exit `0` by default — skills
cross-referencing each other is normal library design — unless
`--strict` gates on them for a library that wants a strict
dependency order. Invalid skills are shown with their errors but
do not affect the exit code; that gate is `audit`.

### Pack a skill for sharing

```bash
skillpack pack skills/my-skill
# packed: my-skill.skillpack.zip
```

Produces a `.skillpack.zip` archive containing the skill folder, and prints
its SHA-256. Packing is reproducible — sorted entries, fixed timestamps and
permissions, caches excluded — so the same folder always packs to identical
bytes and the checksum verifies. Anyone with skillpack can install it with
`skillpack install my-skill.skillpack.zip`.

### Inspect an archive before installing

```bash
skillpack inspect my-skill.skillpack.zip
# my-skill v1.2.0 by Ada
#   What the skill does...
#   my-skill/SKILL.md  (1234 bytes)
#   1 file(s), 1234 bytes unpacked
#   sha256: abc123...
skillpack inspect my-skill.skillpack.zip --json
```

Shows the skill's identity, every file, and the SHA-256 — and validates the
archive shape — without installing anything. Check what you were sent first.

### Compare two skills

```bash
skillpack diff skills/my-skill skills/my-skill-new      # folder vs folder
skillpack diff skills/my-skill my-skill.skillpack.zip   # folder vs archive
skillpack diff old.skillpack.zip new.skillpack.zip --json
# diff: skills/my-skill -> my-skill.skillpack.zip
# frontmatter:
#   version: 1.0.0 -> 1.1.0
#   description: Old routing description. -> New routing description.
# added: examples/new.txt (128 bytes, sha256: abc123...)
# removed: examples/old.txt (64 bytes, sha256: def456...)
# changed: SKILL.md (900 -> 940 bytes)
# --- a/SKILL.md
# +++ b/SKILL.md
# @@ ... @@
# changed: image.png (binary, 1024 -> 2048 bytes, sha256: ... -> ...)
# summary: 1 added, 1 removed, 2 changed, 3 unchanged
```

`inspect` shows what one archive contains; `diff` answers what changed
between the copy you have and the one you are about to install. Each
side is a skill folder or a `.skillpack.zip` archive (its top-level
folder is stripped, so a folder and its own archive compare identical).
Text files get a unified diff, bounded to 200 lines per file with the
truncation counted; binary files are reported by size and SHA-256.
Caches and VCS folders are ignored, as in `pack`. Frontmatter
`name`/`version`/`description` changes are called out first, and
neither side has to be a valid skill — a missing or broken `SKILL.md`
is itself a difference. Exit codes follow `diff(1)`: `0` identical,
`1` different, `2` when the comparison could not be made (missing
path, unsafe archive), so scripts and CI can tell "changed" from
"broken". `--json` emits the full machine-readable report.

### Back up or move the whole library

```bash
skillpack export my-skills-backup.zip              # configured skills directory
skillpack export backup.zip --directory ./skills --json
# exported 12 skill(s) from ./skills -> backup.zip
# sha256: abc123...
skillpack import my-skills-backup.zip              # into the configured directory
skillpack import backup.zip --target ./skills --force --json
# imported: video-captions v1.2.0 -> ./skills/video-captions
# lockfile entries restored: video-captions
```

`pack` shares one skill; `export`/`import` move the whole library —
a new machine, a backup before experimenting, a library handed to a
teammate. The bundle is one deterministic zip (sorted entries, fixed
timestamps and permissions, caches excluded, so the same directory
always exports to identical bytes) containing every valid skill
folder, the lockfile entries for those skills, and a
`skillpack-bundle.json` manifest listing each skill's name, version,
and recorded source. Invalid folders are skipped and reported, never
silently dropped, and export refuses to overwrite an existing archive.

Import is all-or-nothing: unsafe paths (absolute, `..`, backslashes),
symlinks, a manifest that disagrees with the folders inside, any
invalid skill, or — without `--force` — any skill that is already
installed refuses the whole bundle before anything is installed, so a
bad backup can never half-restore over a working library. Restored
lockfile entries merge with the target's existing ones, so
`skillpack update` keeps working after the move.

### Configure the default skills directory

```bash
skillpack config                          # where skills live by default, and why
skillpack config --set-skills-dir ~/my-skills
skillpack config --json
```

`install`, `update`, `pin`, `unpin`, `outdated`, `verify`, `freeze`, `restore`, `stats`, `show`, `rename`, `remove`, `doctor`, `audit`,
`graph`, `list`, `export`, and
`import` use the configured directory
when you don't pass one. It is stored in
`~/.config/skillpack/config.toml`:

```toml
skills_dir = "~/my-skills"
```

Resolution order: `$SKILLPACK_SKILLS_DIR` wins, then the config file
(`$SKILLPACK_CONFIG` and `$XDG_CONFIG_HOME` are honoured), then the
built-in default `~/.config/skills`. `~` and `$VAR` references in the
value are expanded.

### Search your skills and registry

```bash
skillpack search video budget
# credit-saver (installed)
#   Spend fewer generation credits per finished shot.
# thumbnail-design
#   One promise per thumbnail, checked at phone size.
#   skillpack install github:owner/filmmaking-skills/skills/thumbnail-design
```

`find` searches GitHub; `search` searches what is already within
reach — the skills in your skills directory plus a local **registry
index**, a plain JSON file of skills you curate (name, description,
optional `source`/`version`/`author`/`tags`). Every word must match
somewhere; name matches rank above tag matches, which rank above
description matches. Installed skills are marked and shadow index
entries of the same name. `--json` for machines, `--index FILE` for a
specific index (default `~/.config/skillpack/registry.json`, or
`$SKILLPACK_REGISTRY`).

Build an index from any folder of skills and share the file — no
server involved:

```bash
skillpack registry build skills/ --source-prefix github:owner/repo/skills
```

Sources are recorded as `github:owner/repo/skills/<folder>`, so anyone
with the index can install straight from a search result. Invalid
skills refuse the build instead of being silently dropped. Each entry
carries the `tags` declared in that skill's `SKILL.md` frontmatter, so
searching by tag works for a locally built index — and for installed
skills, whose declared tags `search` matches the same way.

### Shell completion

```bash
skillpack completion bash   # or zsh, or fish — prints the script
```

The script is generated from the CLI itself, so it always matches the
installed version: subcommands complete in first position, each
subcommand's options complete after it, and file/directory arguments
fall back to filename completion. Regenerate it after upgrading.

bash — add to `~/.bashrc`:

```bash
eval "$(skillpack completion bash)"
```

zsh — save it as `_skillpack` somewhere on your `$fpath` (before
`compinit` runs in `~/.zshrc`):

```bash
mkdir -p ~/.zsh/completions
skillpack completion zsh > ~/.zsh/completions/_skillpack
# in ~/.zshrc, before compinit:
#   fpath=(~/.zsh/completions $fpath)
#   autoload -Uz compinit && compinit
```

fish — drop it in the completions directory:

```bash
skillpack completion fish > ~/.config/fish/completions/skillpack.fish
```

## Library use

Everything the CLI does is importable:

```python
from skillpack import (audit, build_index, bump_skill, check_outdated, diff_skills, doctor, export_bundle, find_skills,
                       lint_skill,
                       generate_completion, import_bundle, init_skill,
                       inspect_archive,
                       install_from_github,
                       pin_skill, pinned_names, read_lock, record_install,
                       build_anchors, build_autolinks, build_blockquotes, build_math, build_highlights, build_superscripts, build_subscripts, build_kbd, build_catalog, build_emphasis, build_entities, build_strikethrough, build_footnotes, build_inline_code, build_headings, build_lists, build_changelog, build_codeblocks, build_images, build_readme, build_tables, build_skill_index, build_todos, edit_frontmatter, format_skills, generate_toc, read_frontmatter, find_duplicates, library_coverage, related_skills, rename_skill, search, show_skill, unpin_skill, write_readme,
                       install_skill, library_stats, list_skills, pack_skill,
                       skill_graph, validate_skill, verify_library, verify_paths)

init_skill("skills/my-skill")
result = validate_skill("skills/my-skill")
lint = lint_skill("skills/my-skill")  # content-quality pass before publishing
print(lint.ok, [issue.message for issue in lint.issues])
report = doctor("~/.config/skills")   # health-check a whole directory
print(report.ok, report.to_dict()["summary"])
print(result.ok, result.errors)
pack_skill("skills/my-skill")
freshness = check_outdated("~/.config/skills")  # newer versions available?
print(freshness.any_outdated, freshness.summary)
library = library_stats("~/.config/skills", sort="words")  # biggest instruction loads first
print(library.summary, library.longest.name)
changes = diff_skills("skills/my-skill", "my-skill.skillpack.zip")
print(changes.identical, changes.frontmatter_changes)
install_from_github("github:alice/pack/skills/demo")
detail = show_skill("demo", "~/.config/skills")  # one installed skill, in detail
print(detail.ok, detail.source, detail.tags, detail.file_count, detail.bytes)
gate = audit("~/.config/skills")  # validate + doctor + lint, one grade
print(gate.grade, gate.healthy(strict=True))
integrity = verify_library("~/.config/skills")  # files still as installed?
print(integrity.any_modified, integrity.summary)
sent = verify_paths(["credit-saver.skillpack.zip", "bundle.zip"], strict=True)
print(sent.ok, sent.summary)  # archives sound before installing?
web = skill_graph("~/.config/skills")  # how the skills reference each other
print(web.summary, [hub.name for hub in web.hubs], web.cycles)
near = related_skills("~/.config/skills", "demo")  # what goes with demo?
print([(r.name, r.score, r.reasons) for r in near.related])
dupes = find_duplicates("~/.config/skills")  # same skill twice?
coverage = library_coverage("~/.config/skills")  # what is each skill missing?
page = build_catalog("~/.config/skills", title="My Skills").to_html()  # shareable HTML catalog
table = build_skill_index("~/.config/skills").to_markdown()  # README index table
notes = build_changelog("before.json", "~/.config/skills").to_markdown()  # release notes
readmes = write_readme("~/.config/skills")  # a README.md in every skill folder
formatted = format_skills("~/.config/skills", write=False)  # frontmatter canonical?
print(formatted.any_changes, formatted.summary)
toc = generate_toc("skills/my-skill")  # Markdown TOC from SKILL.md headings
blocks = build_codeblocks("./skills", lang="python")  # every Python block
pictures = build_images("./skills")  # image refs + alt/broken-local checks
markers = build_todos("./skills")  # TODO/FIXME/XXX/HACK/NOTE inventory
anchors = build_anchors("./skills")  # #fragment links vs actual headings
notes = build_footnotes("./skills")  # footnote references vs definitions
heading_report = build_headings("./skills")  # heading hierarchy health
list_report = build_lists("./skills")        # list health: empty/numbering/markers/checkboxes
quote_report = build_blockquotes("./skills")  # quote health: empty/depth/spacing/alerts
emphasis_report = build_emphasis("./skills")  # emphasis health: unbalanced/empty/blank-line spans
inline_code_report = build_inline_code("./skills")  # inline-code health: unbalanced/empty/blank-line spans
entity_report = build_entities("./skills")  # entity health: unknown/malformed/missing-semicolon/bare ampersands
struck_report = build_strikethrough("./skills")  # strikethrough health: unbalanced/empty/blank-line/spaced/single-tilde/overlong
autolink_report = build_autolinks("./skills")  # autolink health: empty/malformed/invalid-email/bare-url/bare-email
math_report = build_math("./skills")  # math health: unbalanced/empty/blank-line/spaced/overlong, currency left alone
highlight_report = build_highlights("./skills")  # highlight health: unbalanced/empty/blank-line/spaced/overlong, single equals left alone
superscript_report = build_superscripts("./skills")  # superscript health: unbalanced/empty/blank-line/spaced/overlong, footnote labels and exponents left alone
subscript_report = build_subscripts("./skills")  # subscript health: unbalanced/empty/blank-line/spaced/overlong, strikethrough and approximations left alone
kbd_report = build_kbd("./skills")  # kbd health: unbalanced/empty/blank-line/nested/overlong/malformed, case-insensitive tags and well-formed attributes allowed
links = build_links("./skills")      # every link, classified + checked
print(anchors.summary, [(l.source, l.line, l.status) for l in anchors.links])
print(markers.summary, [(m.source, m.line, m.kind) for m in markers.markers])
print(pictures.summary, [i.src for i in pictures.images])
print(blocks.summary, blocks.blocks[0].content)
print(toc.skills[0].markdown)
print(readmes.summary)  # written/skipped/invalid counts
print(dupes.summary, dupes.groups)
bump = bump_skill("credit-saver", "~/.config/skills", part="minor")
print(bump.old_version, "->", bump.new_version)  # frontmatter + lockfile
pin_skill("credit-saver", "~/.config/skills")  # hold a known-good version
print(pinned_names("~/.config/skills"))        # update skips these
unpin_skill("credit-saver", "~/.config/skills")
packs = find_skills("captions", sort="updated", min_stars=10)  # GitHub finder
print([pack.to_dict() for pack in packs])
```

## Development

```bash
python -m pytest tests/
```

## License

MIT — see [LICENSE](LICENSE).
