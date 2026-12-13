"""Minimal YAML-frontmatter parsing for SKILL.md files.

A skill file starts with a frontmatter block delimited by ``---`` lines::

    ---
    name: video-captions
    description: Write timed captions for short videos.
    ---

    # Video captions
    ...

Only flat ``key: value`` pairs are supported (that is all the skill format
needs), so this module deliberately avoids a PyYAML dependency. Values may be
plain, single-quoted, or double-quoted. Lines starting with ``#`` are treated
as comments.
"""

from __future__ import annotations


class FrontmatterError(ValueError):
    """Raised when a frontmatter block is missing or malformed."""


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Split *text* into ``(frontmatter_dict, body)``.

    Raises :class:`FrontmatterError` if the text does not start with a
    ``---`` block, the block is never closed, or a line inside the block is
    not a ``key: value`` pair.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise FrontmatterError("file does not start with a '---' frontmatter block")

    fields: dict[str, str] = {}
    for index, line in enumerate(lines[1:], start=1):
        stripped = line.strip()
        if stripped == "---":
            body = "\n".join(lines[index + 1 :]).lstrip("\n")
            return fields, body
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in line:
            raise FrontmatterError(
                f"malformed frontmatter line {index + 1}: {line!r} "
                "(expected 'key: value')"
            )
        key, _, value = line.partition(":")
        key = key.strip()
        if not key:
            raise FrontmatterError(f"empty frontmatter key on line {index + 1}")
        if key in fields:
            raise FrontmatterError(f"duplicate frontmatter key: {key!r}")
        fields[key] = _unquote(value)

    raise FrontmatterError("frontmatter block is never closed with '---'")
