import pytest


def write_skill(folder, name=None, description="A useful demo skill for testing purposes.", body="# Demo\n\nDo the thing.\n"):
    folder.mkdir(parents=True, exist_ok=True)
    skill_name = name if name is not None else folder.name
    (folder / "SKILL.md").write_text(
        f"---\nname: {skill_name}\ndescription: {description}\n---\n\n{body}",
        encoding="utf-8",
    )
    return folder


@pytest.fixture
def make_skill(tmp_path):
    """Factory: make_skill('demo') creates a valid skill folder in tmp_path."""

    def _make(folder="demo", **kwargs):
        return write_skill(tmp_path / folder, **kwargs)

    return _make
