"""Minimal YAML-frontmatter parsing for SKILL.md files.

A skill file starts with a frontmatter block delimited by ``---`` lines::

    ---
    name: video-captions
    description: Write timed captions for short videos.
    tags: [video, captions]
    ---

    # Video captions
    ...

Only flat ``key: value`` pairs and flat lists of strings are supported
(that is all the skill format needs), so this module deliberately avoids
a PyYAML dependency. A list value may be written flow-style on one line
(``tags: [video, captions]``) or block-style with ``-`` items::

    tags:
      - video
      - captions

Scalar values may be plain, single-quoted, or double-quoted, as may list
items. Lines starting with ``#`` are treated as comments. Parsed values
are therefore ``str`` for scalars and ``list[str]`` for lists; callers
that expect a scalar must check the type (see :func:`text_field`).
"""

from __future__ import annotations


class FrontmatterError(ValueError):
    """Raised when a frontmatter block is missing or malformed."""


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _split_flow_list(inner: str) -> list[str]:
    """Split the inside of ``[a, 'b, c', d]`` on unquoted commas."""
    items: list[str] = []
    current: list[str] = []
    quote = ""
    for char in inner:
        if quote:
            current.append(char)
            if char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
            current.append(char)
        elif char == ",":
            items.append("".join(current))
            current = []
        else:
            current.append(char)
    items.append("".join(current))
    values = [_unquote(item) for item in items]
    # A single trailing comma is legal YAML: [a, b,] == [a, b]. An empty
    # item anywhere else is kept, so validation can report it.
    if len(values) > 1 and values[-1] == "":
        values.pop()
    if values == [""]:
        return []
    return values


def _parse_value(value: str, line_number: int) -> str | list[str]:
    """Parse one ``key: value`` right-hand side (scalar or flow list)."""
    stripped = value.strip()
    if stripped.startswith("["):
        if not stripped.endswith("]"):
            raise FrontmatterError(
                f"malformed frontmatter line {line_number}: {value!r} "
                "(flow list is never closed with ']')")
        return _split_flow_list(stripped[1:-1])
    return _unquote(value)


def text_field(fields: dict[str, str | list[str]], key: str) -> str:
    """The scalar value of *key*, or ``""`` when absent or a list.

    Lets scalar consumers (name, description, ...) read frontmatter
    without crashing when a list was written where a scalar belongs;
    reporting that mistake is validation's job.
    """
    value = fields.get(key, "")
    return value if isinstance(value, str) else ""


def parse_frontmatter(
    text: str,
) -> tuple[dict[str, str | list[str]], str]:
    """Split *text* into ``(frontmatter_dict, body)``.

    Values are ``str`` for scalars and ``list[str]`` for flow lists
    (``key: [a, b]``) and block lists (``key:`` followed by indented
    ``- item`` lines). Raises :class:`FrontmatterError` if the text
    does not start with a ``---`` block, the block is never closed, a
    line inside the block is not a ``key: value`` pair or a list item
    belonging to the key above it, or a flow list is never closed.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise FrontmatterError("file does not start with a '---' frontmatter block")

    fields: dict[str, str | list[str]] = {}
    # Key whose empty value may still turn into a block list.
    pending_key: str | None = None
    for index, line in enumerate(lines[1:], start=1):
        stripped = line.strip()
        if stripped == "---":
            body = "\n".join(lines[index + 1 :]).lstrip("\n")
            return fields, body
        if not stripped or stripped.startswith("#"):
            continue
        if stripped == "-" or stripped.startswith("- "):
            if pending_key is None:
                raise FrontmatterError(
                    f"malformed frontmatter line {index + 1}: {line!r} "
                    "(list item without a 'key:' line above it)")
            current = fields[pending_key]
            if isinstance(current, str):
                current = fields[pending_key] = []
            current.append(_unquote(stripped[1:]))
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
        fields[key] = _parse_value(value, index + 1)
        # Only an empty value can still collect block-list items; a
        # scalar or flow list is complete on its own line.
        pending_key = key if fields[key] == "" else None

    raise FrontmatterError("frontmatter block is never closed with '---'")
