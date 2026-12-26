"""skillpack — package reusable skills for AI assistants.

A skill is a folder containing a ``SKILL.md`` instruction file with YAML
frontmatter (``name`` and ``description``, optional ``version``/
``author``/``tags``) plus optional supporting files.
skillpack scaffolds, validates, lints, lists, shows, counts declared tags, recommends related skills, finds near-duplicate skills, measures completeness coverage,
renders an HTML catalog of the library, renders a Markdown index table for a README, generates a README for a skill or every skill in a library, formats SKILL.md frontmatter into one canonical shape, views and edits one skill's frontmatter fields, generates a Markdown table of contents from SKILL.md headings,
 renders a skill as one paste-ready prompt with supporting files inlined,
draws a skill or library as a visual tree with valid/invalid marks, inventories and checks every Markdown link (internal, anchor, external), outlines headings with per-section word counts, extracts fenced code blocks with source, line range, and language, extracts Markdown tables with alignments, rows, and defect issues, extracts Markdown image references with alt-text and broken-local checks, inventories TODO/FIXME/XXX/HACK/NOTE work markers with file, line, owner, and context, finds duplicate file contents by hash with wasted bytes, changelogs what changed between two library snapshots, finds, previews, installs, updates, pins known-good versions against updates, bumps
skill versions, checks
for outdated skills, health-checks, packs, inspects, diffs, exports,
imports, configures, renames, removes, prunes junk from, measures, audits, verifies
installed files against their install hashes and packed archives
and bundles before they are installed, freezes and
restores a library recipe, graphs references
between, and searches these folders (installed skills plus a
local registry index) so they can be shared and reused across AI tools,
and generates shell completions for its own CLI.
"""

__version__ = "0.47.0"

from .audit import AuditReport, SkillAudit, audit
from .catalog import (DEFAULT_CATALOG_TITLE, CatalogEntry, CatalogReport,
                      build_catalog, render_catalog, write_catalog)
from .changelog import (DEFAULT_CHANGELOG_TITLE, ChangelogReport, ChangedSkill,
                        FieldChange, LibrarySnapshot, SnapshotEntry,
                        build_changelog, load_snapshot, render_changelog,
                        write_changelog)
from .bump import BUMP_PARTS, BumpReport, BumpResult, bump_skill, bump_skills, bump_version
from .bundle import BundleSkill, ExportResult, ImportResult, export_bundle, import_bundle
from .codeblocks import (CodeBlock, CodeBlocksFile, CodeBlocksReport,
                         build_codeblocks, extract_codeblocks,
                         render_codeblocks, write_codeblocks)
from .completion import SUPPORTED_SHELLS, generate_completion
from .config import Config, config_path, default_skills_dir, load_config, set_skills_dir
from .core import SkillInfo, SkillpackError, init_skill, install_skill, list_skills, remove_skill
from .coverage import CHECKS as COVERAGE_CHECKS
from .coverage import CoverageReport, SkillCoverage, library_coverage
from .diff import DiffResult, FileDiff, FrontmatterChange, diff_skills
from .doctor import DoctorIssue, DoctorReport, doctor
from .duplicates import DuplicatePair, DuplicateReport, find_duplicates
from .dupfiles import (DupFilesReport, DuplicateFileGroup,
                       find_duplicate_files, render_dupfiles)
from .fmt import FIELD_ORDER, FormatReport, SkillFormat, format_skill_text, format_skills
from .freeze import (FreezeEntry, FreezeReport, RestoreEntry, RestoreReport,
                     freeze_library, read_freeze, restore_freeze, write_freeze)
from .frontmatter import FrontmatterError, parse_frontmatter, text_field
from .frontmatter_cmd import (FrontmatterReport, edit_frontmatter,
                              parse_frontmatter_value, read_frontmatter,
                              render_frontmatter)
from .lint import LintIssue, LintResult, lint_skill, lint_skills
from .links import LinkEntry, LinksReport, check_links, render_links
from .lockfile import LOCK_FILENAME, LockEntry, forget_install, hash_skill_files, read_lock, record_install, rename_install
from .outline import (DEFAULT_OUTLINE_MAX_DEPTH, OutlineFile,
                      OutlineReport, OutlineSection, build_outline,
                      parse_outline, render_outline)
from .outdated import OutdatedEntry, OutdatedReport, check_outdated
from .github import FIND_SORTS, GitHubSource, RepoResult, find_skills, install_from_github, parse_github_source
from .graph import BrokenReference, GraphEdge, GraphReport, SkillNode, skill_graph
from .images import (ImageIssue, ImagesFile, ImagesReport,
                     MarkdownImage, build_images, extract_images,
                     render_images, write_images)
from .index import (DEFAULT_INDEX_TITLE, SkillIndexEntry,
                    SkillIndexReport, build_skill_index,
                    render_skill_index, write_skill_index)
from .pack import ArchiveInfo, archive_sha256, inspect_archive, pack_skill, unpack_skill
from .pin import PinReport, PinResult, list_pins, pin_skill, pin_skills, pinned_names, unpin_skill, unpin_skills
from .preview import PreviewResult, preview_install
from .prompt import (DEFAULT_PROMPT_MAX_FILE_BYTES, PromptFile,
                     PromptReport, SkillPrompt, build_prompt,
                     render_skill_prompt)
from .prune import (CACHE_DIRS, CACHE_FILES, CACHE_SUFFIXES, PruneItem,
                    PruneReport, prune_library)
from .registry import RegistryEntry, build_index, load_index, registry_path, search, write_index
from .readme import (README_FILENAME, ReadmeReport, SkillReadme,
                     build_readme, render_skill_readme, write_readme)
from .related import RelatedReport, RelatedSkill, related_skills
from .rename import RenameResult, rename_skill
from .show import SkillDetail, SkillFile, show_skill
from .stats import LibraryStats, SkillStats, library_stats
from .tables import (MarkdownTable, TableIssue, TablesFile,
                     TablesReport, build_tables, extract_tables,
                     render_tables, write_tables)
from .tags import TagCount, TagReport, library_tags
from .toc import (DEFAULT_TOC_MAX_DEPTH, TOC_END, TOC_START, SkillToc,
                  TocEntry, TocReport, extract_headings, generate_toc,
                  github_anchor, insert_toc, render_toc)
from .todos import (ACTIONABLE_KINDS, MARKER_KINDS, TodoMarker,
                    TodosFile, TodosReport, build_todos,
                    extract_todos, render_todos, write_todos)
from .tree import TreeNode, TreeReport, build_tree, render_tree
from .update import UpdateReport, UpdateResult, update_skills
from .validate import ValidationResult, validate_skill
from .verify import (VerifyEntry, VerifyPathResult, VerifyPathsReport,
                     VerifyReport, verify_library, verify_paths)


__all__ = [
    "ACTIONABLE_KINDS",
    "ArchiveInfo",
    "AuditReport",
    "BrokenReference",
    "BUMP_PARTS",
    "CACHE_DIRS",
    "CACHE_FILES",
    "CACHE_SUFFIXES",
    "BumpReport",
    "BumpResult",
    "BundleSkill",
    "CatalogEntry",
    "CatalogReport",
    "CodeBlock",
    "CodeBlocksFile",
    "CodeBlocksReport",
    "ChangedSkill",
    "ChangelogReport",
    "COVERAGE_CHECKS",
    "DEFAULT_CATALOG_TITLE",
    "DEFAULT_CHANGELOG_TITLE",
    "DEFAULT_INDEX_TITLE",
    "DEFAULT_OUTLINE_MAX_DEPTH",
    "DEFAULT_PROMPT_MAX_FILE_BYTES",
    "DEFAULT_TOC_MAX_DEPTH",
    "Config",
    "CoverageReport",
    "DiffResult",
    "DoctorIssue",
    "DoctorReport",
    "DupFilesReport",
    "DuplicateFileGroup",
    "DuplicatePair",
    "DuplicateReport",
    "ExportResult",
    "FIELD_ORDER",
    "FormatReport",
    "FIND_SORTS",
    "FieldChange",
    "FreezeEntry",
    "FreezeReport",
    "FileDiff",
    "FrontmatterChange",
    "FrontmatterError",
    "FrontmatterReport",
    "GitHubSource",
    "GraphEdge",
    "GraphReport",
    "ImageIssue",
    "ImagesFile",
    "ImagesReport",
    "ImportResult",
    "LOCK_FILENAME",
    "LibraryStats",
    "LibrarySnapshot",
    "LintIssue",
    "LinkEntry",
    "LinksReport",
    "LintResult",
    "LockEntry",
    "MarkdownImage",
    "MARKER_KINDS",
    "MarkdownTable",
    "OutlineFile",
    "OutlineReport",
    "OutlineSection",
    "OutdatedEntry",
    "OutdatedReport",
    "PinReport",
    "PinResult",
    "PreviewResult",
    "PromptFile",
    "PromptReport",
    "PruneItem",
    "PruneReport",
    "README_FILENAME",
    "ReadmeReport",
    "SUPPORTED_SHELLS",
    "TOC_END",
    "TOC_START",
    "RegistryEntry",
    "RelatedReport",
    "RelatedSkill",
    "RenameResult",
    "RepoResult",
    "RestoreEntry",
    "RestoreReport",
    "SkillAudit",
    "SkillCoverage",
    "SkillDetail",
    "SkillFormat",
    "SkillFile",
    "SkillIndexEntry",
    "SkillIndexReport",
    "SkillInfo",
    "SnapshotEntry",
    "SkillNode",
    "SkillPrompt",
    "SkillReadme",
    "SkillStats",
    "SkillToc",
    "TableIssue",
    "TodoMarker",
    "TodosFile",
    "TodosReport",
    "TablesFile",
    "TablesReport",
    "TagCount",
    "TagReport",
    "TocEntry",
    "TocReport",
    "TreeNode",
    "TreeReport",
    "UpdateReport",
    "UpdateResult",
    "SkillpackError",
    "ValidationResult",
    "VerifyEntry",
    "VerifyPathResult",
    "VerifyPathsReport",
    "VerifyReport",
    "__version__",
    "archive_sha256",
    "build_prompt",
    "build_tree",
    "bump_skill",
    "bump_skills",
    "bump_version",
    "audit",
    "build_catalog",
    "build_codeblocks",
    "build_changelog",
    "build_readme",
    "build_skill_index",
    "build_images",
    "build_index",
    "build_outline",
    "build_tables",
    "build_todos",
    "check_outdated",
    "check_links",
    "config_path",
    "default_skills_dir",
    "load_config",
    "set_skills_dir",
    "diff_skills",
    "doctor",
    "find_duplicate_files",
    "find_duplicates",
    "export_bundle",
    "extract_codeblocks",
    "extract_images",
    "inspect_archive",
    "init_skill",
    "install_skill",
    "find_skills",
    "forget_install",
    "generate_completion",
    "hash_skill_files",
    "import_bundle",
    "install_from_github",
    "library_coverage",
    "library_stats",
    "library_tags",
    "lint_skill",
    "lint_skills",
    "list_pins",
    "list_skills",
    "load_index",
    "load_snapshot",
    "parse_github_source",
    "read_lock",
    "record_install",
    "remove_skill",
    "rename_install",
    "rename_skill",
    "registry_path",
    "related_skills",
    "render_images",
    "render_links",
    "render_outline",
    "render_catalog",
    "render_codeblocks",
    "render_dupfiles",
    "render_changelog",
    "render_skill_readme",
    "render_skill_index",
    "pack_skill",
    "preview_install",
    "prune_library",
    "parse_frontmatter",
    "parse_frontmatter_value",
    "read_frontmatter",
    "edit_frontmatter",
    "render_frontmatter",
    "parse_outline",
    "text_field",
    "pin_skill",
    "pin_skills",
    "pinned_names",
    "search",
    "show_skill",
    "skill_graph",
    "unpack_skill",
    "unpin_skill",
    "unpin_skills",
    "update_skills",
    "validate_skill",
    "format_skill_text",
    "format_skills",
    "extract_headings",
    "extract_tables",
    "extract_todos",
    "generate_toc",
    "github_anchor",
    "insert_toc",
    "render_skill_prompt",
    "render_tables",
    "render_todos",
    "render_tree",
    "render_toc",
    "freeze_library",
    "read_freeze",
    "restore_freeze",
    "verify_library",
    "verify_paths",
    "write_catalog",
    "write_codeblocks",
    "write_changelog",
    "write_readme",
    "write_skill_index",
    "write_tables",
    "write_todos",
    "write_freeze",
    "write_images",
    "write_index",
]
