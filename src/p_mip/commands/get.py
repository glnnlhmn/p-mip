"""Path: src/p_mip/commands/get.py

Read-only GitHub Projects v2 and issue inspection for ``mip get``.

Operational Role:
    Executes strictly non-mutating ``gh`` CLI queries across projects, sprints,
    repositories, and individual issues:
    - ``mip get -P`` prints open projects as comma-separated lines to stdout
      (``number, title, description``) with no JSON envelope or file output.
    - ``mip get -p <NUM> [-d]`` emits project metadata, custom fields, and
      (with ``-d``) ``readme`` plus summary counts.
    - ``mip get -p <NUM> -I [-d]`` returns open project issues only, sorted by
      repository, with ``state`` distinct from board ``Status`` and Project V2
      custom fields (``sequence``, ``loe_hrs``, ``actual_hrs``, ``target_date``,
      ``priority``).
    - ``mip get -p <NUM> -s <NUM> [-I] [-d]`` computes numeric sprint summaries
      (``open``, ``closed``, ``todo``, ``blocked``) and optionally lists both
      open and closed issues.
    - ``mip get -r <owner/repo> -I [-d]`` lists open repository issues only.
    - ``mip get -r <owner/repo> -i <NUM> [-d]`` returns a single issue.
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

__version__ = "1.0.0+build.8"

__all__ = ["run_get"]

StateMap = dict[tuple[str, int], str]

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


def _extract_name_list(raw: Any, key: str) -> list[str]:
    """Normalize a list of strings or dicts into a list of non-empty strings."""
    if not isinstance(raw, list):
        return []
    result: list[str] = []
    for entry in raw:
        if isinstance(entry, str) and entry.strip():
            result.append(entry.strip())
        elif isinstance(entry, dict) and entry.get(key):
            result.append(str(entry[key]).strip())
    return result


def _extract_milestone_title(raw: Any) -> str | None:
    """Return the milestone title string if present."""
    if isinstance(raw, dict) and raw.get("title"):
        return str(raw["title"]).strip()
    return str(raw).strip() if isinstance(raw, str) and raw.strip() else None


def _extract_optional_hours(raw: Any) -> int | float | None:
    """Return numeric hours (excluding bools), or None for missing/malformed values."""
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return raw
    return None


def _item_repo_and_number(item: dict[str, Any]) -> tuple[str, int] | None:
    """Extract ``(repo, issue_number)`` from a project item, or None for drafts."""
    raw_content = item.get("content")
    if not isinstance(raw_content, dict):
        return None
    repo = raw_content.get("repository")
    number = raw_content.get("number")
    if not isinstance(repo, str) or not repo.strip():
        return None
    if not isinstance(number, int) or isinstance(number, bool):
        return None
    return repo.strip(), number


def _item_state(
    item: dict[str, Any],
    content: dict[str, Any],
    state_map: StateMap | None = None,
) -> str:
    """Return normalized lowercase issue state, falling back to repo state map."""
    raw = content.get("state") or item.get("state")
    if isinstance(raw, str) and raw.strip():
        return raw.strip().lower()
    if state_map is not None:
        pair = _item_repo_and_number(item)
        if pair is not None:
            return state_map.get(pair, "")
    return ""


def _tally_item(
    counts: dict[str, int],
    item: dict[str, Any],
    state_map: StateMap | None = None,
) -> None:
    """Update summary counters for a single project item dict."""
    raw_content = item.get("content")
    content = raw_content if isinstance(raw_content, dict) else {}
    state = _item_state(item, content, state_map)
    if state in ("open", "closed"):
        counts[state] += 1

    # Board Status column drives todo and backlog tallies.
    status = str(item.get("status") or "").strip().lower()
    if status == "todo":
        counts["todo"] += 1
    elif status == "backlog" and "backlog" in counts:
        counts["backlog"] += 1

    # Count any item carrying the ``blocked`` label regardless of Status.
    if "blocked" in _extract_item_labels(item):
        counts["blocked"] += 1


def _summarize_project_items(
    items: list[dict[str, Any]],
    state_map: StateMap | None = None,
) -> dict[str, int]:
    """Compute open, closed, todo, backlog, and blocked counts across items."""
    counts = {
        "open": 0,
        "closed": 0,
        "todo": 0,
        "backlog": 0,
        "blocked": 0,
    }
    for item in items:
        _tally_item(counts, item, state_map)
    return counts


def _summarize_sprint_items(
    items: list[dict[str, Any]],
    state_map: StateMap | None = None,
) -> dict[str, int]:
    """Compute open, closed, todo, and blocked counts for a sprint."""
    counts = {
        "open": 0,
        "closed": 0,
        "todo": 0,
        "blocked": 0,
    }
    for item in items:
        _tally_item(counts, item, state_map)
    return counts


def _attach_project_details(
    issue: dict[str, Any],
    item: dict[str, Any],
    content: dict[str, Any],
) -> None:
    """Attach expanded ``-d`` metadata fields onto a normalized project issue."""
    issue["labels"] = _extract_name_list(item.get("labels"), "name")
    issue["assignees"] = _extract_name_list(item.get("assignees"), "login")
    issue["milestone"] = _extract_milestone_title(item.get("milestone"))
    issue["body"] = content.get("body") or ""
    issue["comments"] = content.get("comments") or []


def _normalize_project_issue(
    item: dict[str, Any],
    *,
    details: bool,
    state_map: StateMap | None = None,
) -> dict[str, Any] | None:
    """Convert a project item into a normalized issue dict, or None for drafts."""
    raw_content = item.get("content")
    content = raw_content if isinstance(raw_content, dict) else {}
    repo = str(content.get("repository") or "").strip()
    if not repo:
        return None

    issue: dict[str, Any] = {
        "repo": repo,
        "number": content.get("number"),
        "title": content.get("title") or item.get("title") or "",
        "state": _item_state(item, content, state_map),
        "status": item.get("status") or "",
        "sprint": item.get("sprint"),
        "sequence": item.get("sequence"),
        "loe_hrs": _extract_optional_hours(item.get("lOE (hrs)")),
        "actual_hrs": _extract_optional_hours(item.get("actual (hrs)")),
        "target_date": item.get("target Date"),
        "priority": item.get("priority"),
    }
    if details:
        _attach_project_details(issue, item, content)
    return issue


def _collect_project_issues(
    scoped_items: list[dict[str, Any]],
    *,
    sprint: int | None,
    details: bool,
    state_map: StateMap,
) -> list[dict[str, Any]]:
    """Normalize, filter (open-only when sprint is None), and sort project issues."""
    normalized: list[dict[str, Any]] = []
    for item in scoped_items:
        issue = _normalize_project_issue(item, details=details, state_map=state_map)
        if issue is None:
            continue
        # TC-04: -p <NUM> -I returns open issues only.
        # TC-33 / TC-34: -p <NUM> -s <NUM> returns both open and closed issues.
        if sprint is None and issue["state"] != "open":
            continue
        normalized.append(issue)
    normalized.sort(key=lambda entry: (entry["repo"], entry["number"] or 0))
    return normalized


def _normalize_repo_issue(
    raw: dict[str, Any],
    *,
    details: bool,
) -> dict[str, Any]:
    """Convert a ``gh issue view/list`` payload into a normalized issue dict."""
    issue: dict[str, Any] = {
        "number": raw.get("number"),
        "title": raw.get("title") or "",
        "state": str(raw.get("state") or "").strip().lower(),
        "url": raw.get("url"),
    }
    if details:
        issue["labels"] = _extract_name_list(raw.get("labels"), "name")
        issue["assignees"] = _extract_name_list(raw.get("assignees"), "login")
        issue["milestone"] = _extract_milestone_title(raw.get("milestone"))
        issue["status"] = raw.get("status") or ""
        issue["body"] = raw.get("body") or ""
        issue["comments"] = raw.get("comments") or []
    return issue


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
    """Fetch all items on a project board."""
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


def _fetch_repo_issue_states(repo: str) -> dict[int, str]:
    """Fetch ``{issue_number: 'open'|'closed'}`` for a repository."""
    payload = run_gh_json(
        [
            "issue",
            "list",
            "--repo",
            repo,
            "--state",
            "all",
            "--json",
            "number,state",
        ]
    )
    if not isinstance(payload, list):
        raise GhInvalidJsonError(
            "Unexpected payload shape from gh issue list.",
            details={"repo": repo},
        )
    states: dict[int, str] = {}
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        number = entry.get("number")
        raw_state = entry.get("state")
        if isinstance(number, int) and not isinstance(number, bool) and isinstance(raw_state, str):
            states[number] = raw_state.strip().lower()
    return states


def _build_state_map(items: list[dict[str, Any]]) -> StateMap:
    """Hydrate issue states once per unique linked repository in ``items``."""
    repos = sorted({pair[0] for item in items if (pair := _item_repo_and_number(item)) is not None})
    state_map: StateMap = {}
    for repo in repos:
        for number, state in _fetch_repo_issue_states(repo).items():
            state_map[(repo, number)] = state
    return state_map


def _fetch_repo_issues(repo: str, *, details: bool) -> list[dict[str, Any]]:
    """Fetch open issues only for a single GitHub repository."""
    fields = "number,title,state,url"
    if details:
        fields = "number,title,state,url,labels,assignees,milestone,body,comments"
    payload = run_gh_json(
        [
            "issue",
            "list",
            "--repo",
            repo,
            "--state",
            "open",
            "--json",
            fields,
        ]
    )
    if not isinstance(payload, list):
        raise GhInvalidJsonError(
            "Unexpected payload shape from gh issue list.",
            details={"repo": repo},
        )
    return [item for item in payload if isinstance(item, dict)]


def _fetch_single_issue(
    repo: str,
    issue_number: int,
    *,
    details: bool,
) -> dict[str, Any]:
    """Fetch metadata for a single GitHub repository issue."""
    fields = "number,title,state,url"
    if details:
        fields = "number,title,state,url,labels,assignees,milestone,body,comments"
    payload = run_gh_json(
        [
            "issue",
            "view",
            str(issue_number),
            "--repo",
            repo,
            "--json",
            fields,
        ]
    )
    if not isinstance(payload, dict):
        raise GhInvalidJsonError(
            "Unexpected payload shape from gh issue view.",
            details={"repo": repo, "issue": issue_number},
        )
    return payload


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
    if details:
        items = _fetch_project_items(owner, project_number)
        state_map = _build_state_map(items)
        data["readme"] = project.get("readme") or ""
        data["summary"] = _summarize_project_items(items, state_map)

    emit_success(
        command="get",
        owner=owner.name,
        owner_type=owner.type,
        args={"project": project_number, "details": details},
        data=data,
        stream=stream,
    )
    return 0


def _handle_project_issues(
    owner: OwnerConfig,
    project_number: int,
    *,
    sprint: int | None,
    list_issues: bool,
    details: bool,
    stream: Any,
) -> int:
    """Emit project-scoped issues and/or numeric sprint summary counts."""
    raw_items = _fetch_project_items(owner, project_number)
    scoped_items = (
        raw_items
        if sprint is None
        else [item for item in raw_items if item.get("sprint") == sprint]
    )
    state_map = _build_state_map(scoped_items)

    data: dict[str, Any] = {}
    args_meta: dict[str, Any] = {
        "project": project_number,
        "list_issues": list_issues,
        "details": details,
    }
    if sprint is not None:
        args_meta["sprint"] = sprint
        data["sprint"] = sprint
        data["summary"] = _summarize_sprint_items(scoped_items, state_map)
    if list_issues:
        data["issues"] = _collect_project_issues(
            scoped_items,
            sprint=sprint,
            details=details,
            state_map=state_map,
        )

    emit_success(
        command="get",
        owner=owner.name,
        owner_type=owner.type,
        args=args_meta,
        data=data,
        stream=stream,
    )
    return 0


def _handle_repo_mode(
    owner: OwnerConfig,
    repo: str,
    *,
    issue_number: int | None,
    details: bool,
    stream: Any,
) -> int:
    """Emit open repository issues or a single issue JSON envelope."""
    if issue_number is not None:
        raw_issue = _fetch_single_issue(repo, issue_number, details=details)
        data: dict[str, Any] = {
            "issue": _normalize_repo_issue(raw_issue, details=details),
        }
        args_meta: dict[str, Any] = {
            "repo": repo,
            "issue": issue_number,
            "details": details,
        }
    else:
        raw_issues = _fetch_repo_issues(repo, details=details)
        data = {
            "issues": [_normalize_repo_issue(entry, details=details) for entry in raw_issues],
        }
        args_meta = {
            "repo": repo,
            "list_issues": True,
            "details": details,
        }

    emit_success(
        command="get",
        owner=owner.name,
        owner_type=owner.type,
        args=args_meta,
        data=data,
        stream=stream,
    )
    return 0


def _validate_flag_conflicts(
    *,
    list_projects: bool,
    project_number: int | None,
    list_issues: bool,
    sprint: int | None,
    repo: str | None,
    issue_number: int | None,
    details: bool,
) -> ConfigInvalidError | None:
    """Reject incompatible or missing primary flag combinations."""
    has_other_flags = any(
        (
            project_number is not None,
            details,
            list_issues,
            sprint is not None,
            repo is not None,
            issue_number is not None,
        )
    )
    rules: list[tuple[bool, str, dict[str, Any]]] = [
        (
            list_projects and has_other_flags,
            "Flag -P cannot be combined with other selection flags.",
            {"list_projects": True},
        ),
        (
            project_number is not None and repo is not None,
            "Flags -p and -r are mutually exclusive.",
            {"project": project_number, "repo": repo},
        ),
        (
            issue_number is not None and repo is None,
            "Flag -i requires -r <owner/repo>.",
            {"issue": issue_number},
        ),
        (
            sprint is not None and project_number is None,
            "Flag -s requires -p <NUM>.",
            {"sprint": sprint},
        ),
        (
            not list_projects and project_number is None and repo is None,
            "Specify -P, -p <NUM>, or -r <owner/repo>.",
            {"list_projects": list_projects},
        ),
    ]
    for failed, message, details_map in rules:
        if failed:
            return ConfigInvalidError(message, details=details_map)
    return None


def _validate_positive_bounds(
    *,
    project_number: int | None,
    sprint: int | None,
    issue_number: int | None,
) -> ConfigInvalidError | None:
    """Ensure provided numeric identifiers are strictly positive integers."""
    checks = (
        ("project", "Project", project_number),
        ("sprint", "Sprint", sprint),
        ("issue", "Issue", issue_number),
    )
    for key, label, value in checks:
        if value is not None and value <= 0:
            return ConfigInvalidError(
                f"{label} number must be a positive integer.",
                details={key: value},
            )
    return None


def _validate_args(
    *,
    list_projects: bool,
    project_number: int | None,
    list_issues: bool,
    sprint: int | None,
    repo: str | None,
    issue_number: int | None,
    details: bool,
) -> ConfigInvalidError | None:
    """Validate flag combinations and positive bounds across Issue #3 and #4."""
    conflict_err = _validate_flag_conflicts(
        list_projects=list_projects,
        project_number=project_number,
        list_issues=list_issues,
        sprint=sprint,
        repo=repo,
        issue_number=issue_number,
        details=details,
    )
    if conflict_err is not None:
        return conflict_err
    return _validate_positive_bounds(
        project_number=project_number,
        sprint=sprint,
        issue_number=issue_number,
    )


# ------------------------------------------------------------------------------
# Public Command Entrypoint
# ------------------------------------------------------------------------------


def run_get(
    *,
    list_projects: bool = False,
    project_number: int | None = None,
    list_issues: bool = False,
    sprint: int | None = None,
    repo: str | None = None,
    issue_number: int | None = None,
    details: bool = False,
    config_path: Path = DEFAULT_RUNTIME_CONFIG,
    stream: Any = None,
    err_stream: Any = None,
) -> int:
    """Execute ``mip get`` across project, sprint, repo, and issue modes.

    Returns ``0`` on success, or ``1`` on validation/config/gh errors.
    """
    validation_err = _validate_args(
        list_projects=list_projects,
        project_number=project_number,
        list_issues=list_issues,
        sprint=sprint,
        repo=repo,
        issue_number=issue_number,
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
        if repo is not None:
            return _handle_repo_mode(
                owner,
                repo,
                issue_number=issue_number,
                details=details,
                stream=stream,
            )
        assert project_number is not None
        if list_issues or sprint is not None:
            return _handle_project_issues(
                owner,
                project_number,
                sprint=sprint,
                list_issues=list_issues,
                details=details,
                stream=stream,
            )
        return _handle_single_project(
            owner,
            project_number,
            details=details,
            stream=stream,
        )
    except PMipError as exc:
        emit_error(command="get", error=exc, stream=err_stream)
        return 1
