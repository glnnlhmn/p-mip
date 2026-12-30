"""Path: src/p_mip/commands/branches.py

Read-only GitHub branch snapshot queries for ``mip branches``.

Operational Role:
 Executes strictly non-mutating ``gh`` CLI queries to collect active remote
 branches and historical PR head branches across repositories:
 - ``mip branches -p <NUM>`` inspects project items, deduplicates linked
   repositories, and prints plain-text branch lines (with ``owner/repo``
   headers when multiple repositories are linked).
 - ``mip branches -r <owner/repo>`` prints plain-text branch lines for one
   repository without a header line.
 - ``-d`` / ``--details`` appends each branch's state (``active``, ``merged``,
   or ``closed``).
 Stdout is always plain text (no JSON envelope). Errors still emit the JSON
 error envelope to stderr via ``emit_error()``.
"""

from __future__ import annotations

import re
import sys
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
from p_mip.output import emit_error

__version__ = "1.0.0+build.2"

__all__ = ["run_branches"]

# Matches strictly two non-empty, slash-free, whitespace-free segments.
_REPO_PATTERN = re.compile(r"^[^/\s]+/[^/\s]+$")
_PR_HISTORY_LIMIT = "200"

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


def _fetch_live_branch_names(repo: str) -> list[str]:
    """Fetch active remote branch names via ``gh api repos/<repo>/branches``."""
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
    return names


def _fetch_pr_history(repo: str) -> list[dict[str, Any]]:
    """Fetch PR head branch names and states via ``gh pr list``."""
    payload = run_gh_json(
        [
            "pr",
            "list",
            "--repo",
            repo,
            "--state",
            "all",
            "--limit",
            _PR_HISTORY_LIMIT,
            "--json",
            "headRefName,state",
        ]
    )
    if not isinstance(payload, list):
        raise GhInvalidJsonError(
            "Unexpected payload shape from gh pr list.",
            details={"repo": repo},
        )

    records: list[dict[str, Any]] = []
    for entry in payload:
        if not isinstance(entry, dict):
            raise GhInvalidJsonError(
                "PR entry must be a JSON object.",
                details={"repo": repo},
            )
        records.append(entry)
    return records


def _fetch_repo_branches(repo: str) -> list[tuple[str, str]]:
    """Return sorted ``(branch_name, state)`` pairs combining live and PR branches.

    Live remote branches always stay ``"active"``. Historical PR branches not
    present remotely resolve to ``"merged"`` if any PR merged, else ``"closed"``.
    """
    branch_states: dict[str, str] = {name: "active" for name in _fetch_live_branch_names(repo)}
    for pr in _fetch_pr_history(repo):
        raw_name = pr.get("headRefName")
        if not isinstance(raw_name, str) or not raw_name.strip():
            continue
        name = raw_name.strip()
        if branch_states.get(name) == "active":
            continue
        pr_state = str(pr.get("state") or "").upper()
        if pr_state == "MERGED":
            branch_states[name] = "merged"
        elif name not in branch_states:
            branch_states[name] = "closed"

    return sorted(branch_states.items(), key=lambda pair: pair[0])


# ------------------------------------------------------------------------------
# Plain-Text Formatting Helpers
# ------------------------------------------------------------------------------


def _format_branch_line(name: str, state: str, *, details: bool) -> str:
    """Format one branch line for plain stdout output."""
    if details:
        return f"{name}  {state}"
    return name


def _emit_plain_branches(
    repos_data: list[tuple[str, list[tuple[str, str]]]],
    *,
    details: bool,
    stream: Any,
) -> None:
    """Write plain-text branch lines directly to stdout (no JSON envelope)."""
    if not repos_data:
        return

    target = stream if stream is not None else sys.stdout
    show_headers = len(repos_data) > 1
    blocks: list[str] = []

    for repo_name, branches in repos_data:
        lines = [_format_branch_line(name, state, details=details) for name, state in branches]
        if show_headers:
            blocks.append("\n".join([repo_name, *lines]))
        elif lines:
            blocks.append("\n".join(lines))

    if blocks:
        target.write("\n\n".join(blocks) + "\n")


# ------------------------------------------------------------------------------
# Mode Handlers
# ------------------------------------------------------------------------------


def _handle_project_branches(
    owner: OwnerConfig,
    project_number: int,
    *,
    details: bool,
    stream: Any,
) -> int:
    """Emit plain-text branch lists for all repositories linked to a project."""
    items = _fetch_project_items(owner, project_number)
    linked_repos = _extract_linked_repos(items)
    repos_data = [(repo_name, _fetch_repo_branches(repo_name)) for repo_name in linked_repos]
    _emit_plain_branches(repos_data, details=details, stream=stream)
    return 0


def _handle_repo_branches(
    repo: str,
    *,
    details: bool,
    stream: Any,
) -> int:
    """Emit plain-text branch list for a single repository."""
    branches = _fetch_repo_branches(repo)
    _emit_plain_branches([(repo, branches)], details=details, stream=stream)
    return 0


# ------------------------------------------------------------------------------
# Public Command Entrypoint
# ------------------------------------------------------------------------------


def run_branches(
    *,
    project_number: int | None = None,
    repo: str | None = None,
    details: bool = False,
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
            return _handle_repo_branches(normalized_repo, details=details, stream=stream)
        assert project_number is not None
        return _handle_project_branches(owner, project_number, details=details, stream=stream)
    except PMipError as exc:
        emit_error(command="branches", error=exc, stream=err_stream)
        return 1
