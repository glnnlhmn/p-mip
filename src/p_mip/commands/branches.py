"""Path: src/p_mip/commands/branches.py

Read-only GitHub branch snapshot queries for ``mip branches``.

Operational Role:
 Executes strictly non-mutating ``gh`` CLI queries to collect active branch
 names across repositories:
 - ``mip branches -p <NUM>`` inspects project items, deduplicates linked
   repositories, and emits sorted plain-string branch lists per repository.
 - ``mip branches -r <owner/repo>`` queries branches for a single repository.
 All modes emit the standard JSON envelope to stdout with zero file output.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from p_mip.config import (
    DEFAULT_RUNTIME_CONFIG,
    ConfigError,
    OwnerConfig,
    load_runtime_config,
)
from p_mip.errors import ConfigInvalidError, GhInvalidJsonError, PMipError
from p_mip.gh_client import run_gh_json
from p_mip.output import emit_error, emit_success

__version__ = "1.0.0+build.1"

__all__ = ["run_branches"]

# Matches strictly two non-empty, slash-free, whitespace-free segments.
_REPO_PATTERN = re.compile(r"^[^/\s]+/[^/\s]+$")

# ------------------------------------------------------------------------------
# Input Validation Helpers
# ------------------------------------------------------------------------------


def _validate_project_number(project_number: Any) -> ConfigInvalidError | None:
    """Reject non-integer, boolean, or non-positive project numbers."""
    # Check bool explicitly because bool is a subclass of int in Python.
    if isinstance(project_number, bool) or not isinstance(project_number, int):
        return ConfigInvalidError(
            "Project number must be a positive integer.",
            details={"project": project_number},
        )
    if project_number <= 0:
        return ConfigInvalidError(
            "Project number must be a positive integer.",
            details={"project": project_number},
        )
    return None


def _normalize_repo(repo: Any) -> tuple[str | None, ConfigInvalidError | None]:
    """Validate and strip an ``owner/repo`` string."""
    if not isinstance(repo, str):
        return None, ConfigInvalidError(
            "Repository must be a string in 'owner/repo' format.",
            details={"repo": repo},
        )
    cleaned = repo.strip()
    if not _REPO_PATTERN.match(cleaned):
        return None, ConfigInvalidError(
            "Repository must be in 'owner/repo' format.",
            details={"repo": repo},
        )
    return cleaned, None


def _validate_args(
    *,
    project_number: Any,
    repo: Any,
) -> tuple[str | None, ConfigInvalidError | None]:
    """Validate flag exclusivity, presence, types, and formats."""
    has_project = project_number is not None
    has_repo = repo is not None

    if has_project and has_repo:
        return None, ConfigInvalidError(
            "Flags -p and -r are mutually exclusive.",
            details={"project": project_number, "repo": repo},
        )
    if not has_project and not has_repo:
        return None, ConfigInvalidError(
            "Specify either -p <NUM> or -r <owner/repo>.",
            details={},
        )
    if has_project:
        return None, _validate_project_number(project_number)
    return _normalize_repo(repo)


# ------------------------------------------------------------------------------
# GitHub CLI Fetch & Extraction Helpers
# ------------------------------------------------------------------------------


def _fetch_project_items(
    owner: OwnerConfig,
    project_number: int,
) -> list[dict[str, Any]]:
    """Fetch all items on a GitHub Projects v2 board."""
    payload = run_gh_json(
        [
            "project",
            "item-list",
            str(project_number),
            "--owner",
            owner.name,
            "--format",
            "json",
        ]
    )
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise GhInvalidJsonError(
            "Unexpected payload shape from gh project item-list.",
            details={"project": project_number},
        )
    return [item for item in payload["items"] if isinstance(item, dict)]


def _extract_linked_repos(items: list[dict[str, Any]]) -> list[str]:
    """Return sorted, deduplicated repository names linked to project items."""
    repos: set[str] = set()
    for item in items:
        raw_content = item.get("content")
        if not isinstance(raw_content, dict):
            continue
        repo = raw_content.get("repository")
        if isinstance(repo, str) and repo.strip():
            repos.add(repo.strip())
    return sorted(repos)


def _fetch_repo_branches(repo: str) -> list[str]:
    """Fetch and deterministically sort plain-string branch names for one repo."""
    payload = run_gh_json(
        [
            "api",
            f"repos/{repo}/branches",
            "--paginate",
        ]
    )
    if not isinstance(payload, list):
        raise GhInvalidJsonError(
            "Unexpected payload shape from gh api branches.",
            details={"repo": repo},
        )

    names: list[str] = []
    for entry in payload:
        if not isinstance(entry, dict):
            raise GhInvalidJsonError(
                "Branch entry must be a JSON object.",
                details={"repo": repo},
            )
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            raise GhInvalidJsonError(
                "Branch entry missing string 'name' field.",
                details={"repo": repo},
            )
        names.append(name)
    return sorted(names)


# ------------------------------------------------------------------------------
# Mode Handlers
# ------------------------------------------------------------------------------


def _handle_project_branches(
    owner: OwnerConfig,
    project_number: int,
    stream: Any,
) -> int:
    """Emit branch snapshots for all repositories linked to a project."""
    items = _fetch_project_items(owner, project_number)
    linked_repos = _extract_linked_repos(items)
    repos_data = [
        {"repo": repo_name, "branches": _fetch_repo_branches(repo_name)}
        for repo_name in linked_repos
    ]
    emit_success(
        command="branches",
        owner=owner.name,
        owner_type=owner.type,
        args={"project": project_number},
        data={"repos": repos_data},
        stream=stream,
    )
    return 0


def _handle_repo_branches(
    owner: OwnerConfig,
    repo: str,
    stream: Any,
) -> int:
    """Emit branch snapshot for a single repository."""
    branches = _fetch_repo_branches(repo)
    emit_success(
        command="branches",
        owner=owner.name,
        owner_type=owner.type,
        args={"repo": repo},
        data={"repos": [{"repo": repo, "branches": branches}]},
        stream=stream,
    )
    return 0


# ------------------------------------------------------------------------------
# Public Command Entrypoint
# ------------------------------------------------------------------------------


def run_branches(
    *,
    project_number: int | None = None,
    repo: str | None = None,
    config_path: Path = DEFAULT_RUNTIME_CONFIG,
    stream: Any = None,
    err_stream: Any = None,
) -> int:
    """Execute ``mip branches`` across project or single-repository modes.

    Returns ``0`` on success, or ``1`` on validation/config/gh errors.
    """
    normalized_repo, validation_err = _validate_args(
        project_number=project_number,
        repo=repo,
    )
    if validation_err is not None:
        emit_error(command="branches", error=validation_err, stream=err_stream)
        return 1

    try:
        owner = load_runtime_config(config_path)
    except ConfigError as exc:
        err = ConfigInvalidError(str(exc), details={"config_path": str(config_path)})
        emit_error(command="branches", error=err, stream=err_stream)
        return 1

    try:
        if normalized_repo is not None:
            return _handle_repo_branches(owner, normalized_repo, stream=stream)
        assert project_number is not None
        return _handle_project_branches(owner, project_number, stream=stream)
    except PMipError as exc:
        emit_error(command="branches", error=exc, stream=err_stream)
        return 1
