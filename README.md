# skillpack

Install, check and share skills for AI assistants.

A skill is a folder with a `SKILL.md` file: instructions for one job, written once and reused across tools. skillpack is the small tool that manages those folders, so a skill you write can be checked, installed and shared like a package.

## What it does

- Create a skill from a template, and validate it is well-formed
- Install skills from a folder, a zip, or GitHub
- Check links, headings, lists, blockquotes, emphasis, inline code, entities, strikethrough, autolinks, math, highlights, superscripts, subscripts, kbd keyboard keys, tables and footnotes inside skills
- Pack a skill for sharing, and verify it before installing

Pure Python, no dependencies. 1351 tests.

## Try it

```bash
pip install skill-pack
skillpack --help
```

Full command reference: [docs/full-reference.md](docs/full-reference.md) · MIT licence
