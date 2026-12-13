"""skillpack — package reusable skills for AI assistants.

A skill is a folder containing a ``SKILL.md`` instruction file with YAML
frontmatter (``name`` and ``description``) plus optional supporting files.
skillpack scaffolds, validates, lists, installs, and packs these folders so
they can be shared and reused across AI tools.
"""

from .core import SkillInfo, SkillpackError, init_skill, install_skill, list_skills
from .frontmatter import FrontmatterError, parse_frontmatter
from .pack import pack_skill, unpack_skill
from .validate import ValidationResult, validate_skill

__version__ = "0.1.2"

__all__ = [
    "FrontmatterError",
    "SkillInfo",
    "SkillpackError",
    "ValidationResult",
    "__version__",
    "init_skill",
    "install_skill",
    "list_skills",
    "pack_skill",
    "parse_frontmatter",
    "unpack_skill",
    "validate_skill",
]
