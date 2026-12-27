"""Path: src/p_mip/commands/get.py

Read-only GitHub Projects v2 inspection for ``mip get -P`` and ``mip get -p``.

Operational Role:
 Executes strictly non-mutating ``gh`` CLI queries against the configured
 owner and target GitHub Projects v2 board:
 - ``mip get -P`` prints open projects as comma-separated lines to stdout
   (``number, title, description``) with no JSON envelope or file output.
 - ``mip get -p <NUM>`` emits core project metadata and custom field
   definitions in the standard JSON envelope.
 - ``mip get -p <NUM> -d`` expands the ``-p`` payload with the project
   ``readme`` and summary counts (``open``, ``closed``, ``todo``,
   ``backlog``, ``blocked``).
"""

from __future__ import annotations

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
from p_mip.output import emit_error, emit_success

__version__ = "1.0.0+build.3"

__all__ = ["run_get"]

# ------------------------------------------------------------------------------
# Project Item Summary & Formatting Helpers
# ------------------------------------------------------------------------------


def _format_project_csv_line(project: dict[str, Any]) -> str:
    """Format a single project record as ``number, title, description``."""
    # Coerce missing/None values cleanly so output lines stay predictable.
    number = project.get("number", "")
    title = str(project.get("title") or "").strip()
    description = str(project.get("shortDescription") or "").strip()
    return f"{number}, {title}, {description}"


def _extract_item_labels(item: dict[str, Any]) -> set[str]:
    """Return normalized lowercase label names attached to a project item."""
    # Draft items may omit labels altogether; treat missing values as empty.
    raw_labels = item.get("labels")
    if not isinstance(raw_labels, list):
        return set()
    names: set[str] = set()
    for entry in raw_labels:
        if isinstance(entry, str):
            names.add(entry.strip().lower())
        elif isinstance(entry, dict) and entry.get("name"):
            names.add(str(entry["name"]).strip().lower())
    return names


def _tally_item(counts: dict[str, int], item: dict[str, Any]) -> None:
    """Update summary counters for a single project item dict."""
    # Bind raw_content first so mypy narrows away None on .get() calls.
    raw_content = item.get("content")
    content = raw_content if isinstance(raw_content, dict) else {}
    state = str(content.get("state") or item.get("state") or "").strip().lower()
    if state == "open":
        counts["open"] += 1
    elif state == "closed":
        counts["closed"] += 1

    # Board Status column drives todo and backlog tallies.
    status = str(item.get("status") or "").strip().lower()
    if status == "todo":
        counts["todo"] += 1
    elif status == "backlog":
        counts["backlog"] += 1

    # Count any item carrying the ``blocked`` label regardless of Status.
    if "blocked" in _extract_item_labels(item):
        counts["blocked"] += 1


def _summarize_project_items(items: list[dict[str, Any]]) -> dict[str, int]:
    """Compute open, closed, todo, backlog, and blocked counts across items."""
    counts = {
        "open": 0,
        "closed": 0,
        "todo": 0,
        "backlog": 0,
        "blocked": 0,
    }
    # _fetch_project_items already filters out non-dict entries.
    for item in items:
        _tally_item(counts, item)
    return counts


# ------------------------------------------------------------------------------
# GitHub CLI Fetch Helpers
# ------------------------------------------------------------------------------


def _fetch_open_projects(owner: OwnerConfig) -> list[dict[str, Any]]:
    """Fetch all open GitHub Projects v2 for the configured owner."""
    payload = run_gh_json(
        [
            "project",
            "list",
            "--owner",
            owner.name,
            "--format",
            "json",
        ]
    )
    if not isinstance(payload, dict) or not isinstance(payload.get("projects"), list):
        raise GhInvalidJsonError(
            "Unexpected payload shape from gh project list.",
            details={"expected_key": "projects"},
        )
    # Strictly exclude closed projects from the -P listing.
    return [
        proj
        for proj in payload["projects"]
        if isinstance(proj, dict) and not bool(proj.get("closed", False))
    ]


def _fetch_project_detail(
    owner: OwnerConfig,
    project_number: int,
) -> dict[str, Any]:
    """Fetch metadata for a single GitHub Projects v2 board."""
    payload = run_gh_json(
        [
            "project",
            "view",
            str(project_number),
            "--owner",
            owner.name,
            "--format",
            "json",
        ]
    )
    if not isinstance(payload, dict):
        raise GhInvalidJsonError(
            "Unexpected payload shape from gh project view.",
            details={"project": project_number},
        )
    return payload


def _fetch_project_fields(
    owner: OwnerConfig,
    project_number: int,
) -> list[dict[str, Any]]:
    """Fetch custom field definitions for a single GitHub Projects v2 board."""
    payload = run_gh_json(
        [
            "project",
            "field-list",
            str(project_number),
            "--owner",
            owner.name,
            "--format",
            "json",
        ]
    )
    if not isinstance(payload, dict) or not isinstance(payload.get("fields"), list):
        raise GhInvalidJsonError(
            "Unexpected payload shape from gh project field-list.",
            details={"project": project_number},
        )
    return [field for field in payload["fields"] if isinstance(field, dict)]


def _fetch_project_items(
    owner: OwnerConfig,
    project_number: int,
) -> list[dict[str, Any]]:
    """Fetch all items on a project board (reused by Issue #4)."""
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


# ------------------------------------------------------------------------------
# Mode Handlers & Guard Validation
# ------------------------------------------------------------------------------


def _handle_list_projects(owner: OwnerConfig, stream: Any) -> int:
    """Print open projects as comma-separated lines directly to stdout."""
    projects = _fetch_open_projects(owner)
    target = stream if stream is not None else sys.stdout
    for project in projects:
        target.write(_format_project_csv_line(project) + "\n")
    return 0


def _handle_single_project(
    owner: OwnerConfig,
    project_number: int,
    *,
    details: bool,
    stream: Any,
) -> int:
    """Build and emit the JSON envelope for ``mip get -p <NUM>``."""
    project = _fetch_project_detail(owner, project_number)
    fields = _fetch_project_fields(owner, project_number)

    data: dict[str, Any] = {
        "number": project.get("number", project_number),
        "title": project.get("title"),
        "description": project.get("shortDescription") or "",
        "url": project.get("url"),
        "fields": fields,
    }
    # Only include readme and item summary counts when -d is explicitly set.
    if details:
        items = _fetch_project_items(owner, project_number)
        data["readme"] = project.get("readme") or ""
        data["summary"] = _summarize_project_items(items)

    emit_success(
        command="get",
        owner=owner.name,
        owner_type=owner.type,
        args={"project": project_number, "details": details},
        data=data,
        stream=stream,
    )
    return 0


def _validate_args(
    *,
    list_projects: bool,
    project_number: int | None,
    details: bool,
) -> ConfigInvalidError | None:
    """Validate flag combinations and project number bounds for Issue #3."""
    if list_projects and (project_number is not None or details):
        return ConfigInvalidError(
            "Flag -P cannot be combined with -p or -d.",
            details={
                "list_projects": list_projects,
                "project": project_number,
                "details": details,
            },
        )
    if not list_projects and project_number is None:
        return ConfigInvalidError(
            "Specify either -P or -p <NUM>.",
            details={"list_projects": list_projects, "project": project_number},
        )
    if project_number is not None and project_number <= 0:
        return ConfigInvalidError(
            "Project number must be a positive integer.",
            details={"project": project_number},
        )
    return None


# ------------------------------------------------------------------------------
# Public Command Entrypoint
# ------------------------------------------------------------------------------


def run_get(
    *,
    list_projects: bool = False,
    project_number: int | None = None,
    details: bool = False,
    config_path: Path = DEFAULT_RUNTIME_CONFIG,
    stream: Any = None,
    err_stream: Any = None,
) -> int:
    """Execute ``mip get -P`` or ``mip get -p <NUM> [-d]``.

    Returns ``0`` on success, or ``1`` on validation/config/gh errors.
    """
    validation_err = _validate_args(
        list_projects=list_projects,
        project_number=project_number,
        details=details,
    )
    if validation_err is not None:
        emit_error(command="get", error=validation_err, stream=err_stream)
        return 1

    try:
        owner = load_runtime_config(config_path)
    except ConfigError as exc:
        err = ConfigInvalidError(str(exc), details={"config_path": str(config_path)})
        emit_error(command="get", error=err, stream=err_stream)
        return 1

    try:
        if list_projects:
            return _handle_list_projects(owner, stream=stream)
        assert project_number is not None
        return _handle_single_project(
            owner,
            project_number,
            details=details,
            stream=stream,
        )
    except PMipError as exc:
        emit_error(command="get", error=exc, stream=err_stream)
        return 1
