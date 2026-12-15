"""skillpack — package reusable skills for AI assistants.

A skill is a folder containing a ``SKILL.md`` instruction file with YAML
frontmatter (``name`` and ``description``) plus optional supporting files.
skillpack scaffolds, validates, lists, finds, installs, health-checks,
packs, inspects, and configures these folders so they can be shared and reused across AI tools.
"""

__version__ = "0.7.0"

from .config import Config, config_path, default_skills_dir, load_config, set_skills_dir
from .core import SkillInfo, SkillpackError, init_skill, install_skill, list_skills
from .doctor import DoctorIssue, DoctorReport, doctor
from .frontmatter import FrontmatterError, parse_frontmatter
from .lockfile import LOCK_FILENAME, LockEntry, read_lock, record_install
from .github import GitHubSource, RepoResult, find_skills, install_from_github, parse_github_source
from .pack import ArchiveInfo, archive_sha256, inspect_archive, pack_skill, unpack_skill
from .validate import ValidationResult, validate_skill


__all__ = [
    "ArchiveInfo",
    "Config",
    "DoctorIssue",
    "DoctorReport",
    "FrontmatterError",
    "GitHubSource",
    "LOCK_FILENAME",
    "LockEntry",
    "RepoResult",
    "SkillInfo",
    "SkillpackError",
    "ValidationResult",
    "__version__",
    "archive_sha256",
    "config_path",
    "default_skills_dir",
    "load_config",
    "set_skills_dir",
    "doctor",
    "inspect_archive",
    "init_skill",
    "install_skill",
    "find_skills",
    "install_from_github",
    "list_skills",
    "parse_github_source",
    "read_lock",
    "record_install",
    "pack_skill",
    "parse_frontmatter",
    "unpack_skill",
    "validate_skill",
]
