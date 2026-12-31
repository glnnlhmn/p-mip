"""Path: tests/test_commands/test_get.py

Offline unit, regression, and integrity tests for ``p_mip.commands.get``.

Operational Role:
    Verifies the read-only ``mip get`` command handlers across project listing
    (``-P``), single-project inspection (``-p``), project and repo issue queries
    (``-I``, ``-r``), numeric sprint filtering and summaries (``-s``), single-issue
    lookup (``-i``), and expanded detail output (``-d``). Uses shared fixtures and
    helpers from ``tests/conftest.py`` to enforce open-only CSV stdout for ``-P``,
    open-only filtering for ``-p -I``, open+closed reporting for ``-p -s``,
    real repo state hydration (Issues #21/#22), Project V2 custom fields
    (Issue #34 / TC-46 to TC-51), defensive flag/bounds/payload-shape error
    mapping, and zero stray file creation.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest

from p_mip.commands import get as cmd_get
from p_mip.config import ConfigError, OwnerConfig
from p_mip.errors import GhApiError, GhInvalidJsonError, GhNotFoundError
from tests.conftest import parse_json_stream

__version__ = "1.0.0+build.12"

# ------------------------------------------------------------------------------
# Module-Level Parameter Sets (Guard Cases)
# ------------------------------------------------------------------------------

INVALID_FLAG_CASES = [
    pytest.param(True, None, True, id="TC-19_P_with_d"),
    pytest.param(True, 5, False, id="TC-19_P_with_p"),
    pytest.param(False, None, False, id="TC-19_missing_primary_flag"),
    pytest.param(False, 0, False, id="TC-20_project_zero"),
    pytest.param(False, -3, False, id="TC-20_project_negative"),
]

GH_ERROR_CASES = [
    pytest.param(
        GhNotFoundError("gh missing"),
        "GH_NOT_FOUND",
        id="TC-21_gh_not_found",
    ),
    pytest.param(
        GhApiError("gh failed"),
        "GH_API_ERROR",
        id="TC-21_gh_api_error",
    ),
    pytest.param(
        GhInvalidJsonError("bad json"),
        "GH_INVALID_JSON",
        id="TC-22_gh_invalid_json",
    ),
]

ISSUE4_P_CONFLICT_CASES = [
    pytest.param({"list_issues": True}, id="TC-35_P_with_I"),
    pytest.param({"sprint": 1}, id="TC-35_P_with_s"),
    pytest.param({"issue_number": 4}, id="TC-35_P_with_i"),
    pytest.param({"repo": "glnnlhmn/p-mip"}, id="TC-35_P_with_r"),
]

ISSUE4_NON_POSITIVE_CASES = [
    pytest.param({"project_number": 5, "sprint": 0}, id="TC-38_sprint_zero"),
    pytest.param({"project_number": 5, "sprint": -1}, id="TC-38_sprint_negative"),
    pytest.param({"repo": "glnnlhmn/p-mip", "issue_number": 0}, id="TC-38_issue_zero"),
    pytest.param(
        {"repo": "glnnlhmn/p-mip", "issue_number": -2},
        id="TC-38_issue_negative",
    ),
]


def _make_item_list_gh_stub(
    items: list[dict[str, Any]],
    repo_states: dict[str, list[dict[str, Any]]] | None = None,
) -> Any:
    """Build a fake ``run_gh_json`` handler for item-list and issue state calls."""

    def _fake_gh(args: list[str]) -> Any:
        if args[:2] == ["project", "item-list"]:
            return {"items": items}
        if args[:2] == ["issue", "list"]:
            repo = args[args.index("--repo") + 1]
            return (repo_states or {}).get(repo, [])
        raise AssertionError(f"Unexpected call: {args}")

    return _fake_gh


# ------------------------------------------------------------------------------
# GROUP 1: Smoke & Primary Entrypoints
# Note: End-to-end happy paths for -P (CSV stdout), -p, and -p -I.
# ------------------------------------------------------------------------------


@pytest.mark.smoke
@pytest.mark.unit
def test_list_projects_outputs_open_csv_lines(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-01: -P prints open projects as comma-separated lines to stdout."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        lambda _args: {
            "projects": [
                {
                    "number": 5,
                    "title": "First Light",
                    "shortDescription": "CLI",
                    "closed": False,
                },
                {
                    "number": 3,
                    "title": "gen-desk",
                    "shortDescription": "Genealogy",
                    "closed": False,
                },
                {
                    "number": 4,
                    "title": "Old",
                    "shortDescription": "Archived",
                    "closed": True,
                },
            ]
        },
    )
    out = io.StringIO()
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(list_projects=True, stream=out, err_stream=err)

    # Assert
    assert code == 0
    assert err.getvalue() == ""
    assert out.getvalue().splitlines() == [
        "5, First Light, CLI",
        "3, gen-desk, Genealogy",
    ]


@pytest.mark.smoke
@pytest.mark.unit
def test_get_project_issues_open_only(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify TC-04: -p 5 -I returns open issues only, sorted by repo."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        _make_item_list_gh_stub(sample_multi_repo_project_items),
    )
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(
        project_number=5,
        list_issues=True,
        details=False,
        stream=out,
    )

    # Assert
    assert code == 0
    issues = parse_json_stream(out)["data"]["issues"]
    assert all(issue["state"] == "open" for issue in issues)
    assert [issue["repo"] for issue in issues] == sorted(issue["repo"] for issue in issues)
    assert "glnnlhmn/crisp-ci" not in [issue["repo"] for issue in issues]
    assert "body" not in issues[0]
    assert "comments" not in issues[0]


# ------------------------------------------------------------------------------
# GROUP 2: Core Logic & Happy Paths
# Note: Single project (-p / -p -d), repo issues (-r -I / -r -I -d), sprint
# summaries (-p -s / -p -s -I), single issue (-r -i / -r -i -d), -p -I -d,
# and Project V2 custom field extraction (Issue #34: TC-46, TC-48, TC-50, TC-51).
# ------------------------------------------------------------------------------


@pytest.mark.unit
def test_single_project_without_details_omits_readme_and_summary(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_project_view: dict[str, Any],
    sample_project_fields_list: list[dict[str, Any]],
) -> None:
    """Verify TC-02: -p <NUM> returns metadata and fields without readme/summary."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[1] == "view":
            return sample_project_view
        if args[1] == "field-list":
            return {"fields": sample_project_fields_list}
        raise AssertionError(f"Unexpected call: {args}")

    monkeypatch.setattr(cmd_get, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, details=False, stream=out)

    # Assert
    assert code == 0
    payload = parse_json_stream(out)
    data = payload["data"]
    assert payload["meta"]["command"] == "get"
    assert data["number"] == 5
    assert data["title"] == "p-mip: First Light"
    assert data["description"] == "Core CLI build"
    assert data["url"].endswith("/projects/5")
    assert len(data["fields"]) == 4
    assert "readme" not in data
    assert "summary" not in data


@pytest.mark.unit
def test_single_project_with_details_includes_readme_and_counts(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_project_view: dict[str, Any],
    sample_project_fields_list: list[dict[str, Any]],
) -> None:
    """Verify TC-03: -p <NUM> -d includes readme and project summary counts."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[1] == "view":
            return sample_project_view
        if args[1] == "field-list":
            return {"fields": sample_project_fields_list}
        if args[1] == "item-list":
            return {
                "items": [
                    {
                        "status": "Todo",
                        "labels": ["bug", "blocked"],
                        "content": {"state": "OPEN"},
                    },
                    {
                        "status": "Backlog",
                        "labels": [{"name": "blocked"}, 123, {"color": "fff"}],
                        "content": {"state": "OPEN"},
                    },
                    {
                        "status": "Done",
                        "labels": "not-a-list",
                        "content": {"state": "CLOSED"},
                    },
                    {
                        "status": "In Progress",
                        "labels": None,
                        "content": None,
                    },
                ]
            }
        raise AssertionError(f"Unexpected call: {args}")

    monkeypatch.setattr(cmd_get, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, details=True, stream=out)

    # Assert
    assert code == 0
    data = parse_json_stream(out)["data"]
    assert data["readme"] == "# Project README"
    assert data["summary"] == {
        "open": 2,
        "closed": 1,
        "todo": 1,
        "backlog": 1,
        "blocked": 2,
    }


@pytest.mark.unit
def test_repo_issues_returns_open_only(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify -r <owner/repo> -I queries --state open and returns open issues."""
    # Arrange
    seen_args: list[list[str]] = []
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        seen_args.append(list(args))
        return [
            {
                "number": 4,
                "title": "Query open issues",
                "state": "OPEN",
                "labels": [{"name": "enhancement"}],
            },
            {
                "number": 9,
                "title": "Update docs",
                "state": "OPEN",
                "labels": [{"name": "documentation"}],
            },
        ]

    monkeypatch.setattr(cmd_get, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(
        repo="glnnlhmn/p-mip",
        list_issues=True,
        stream=out,
    )

    # Assert
    assert code == 0
    assert seen_args[0][:2] == ["issue", "list"]
    assert "--state" in seen_args[0]
    assert "open" in seen_args[0]
    issues = parse_json_stream(out)["data"]["issues"]
    assert len(issues) == 2
    assert all(issue["state"] == "open" for issue in issues)


@pytest.mark.unit
def test_repo_issues_with_details_expands_metadata(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify -r -I -d requests expanded fields and tolerates malformed list entries."""
    # Arrange
    seen_args: list[list[str]] = []
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        seen_args.append(list(args))
        return [
            {
                "number": 4,
                "title": "Query open issues",
                "state": "OPEN",
                "url": "https://github.com/glnnlhmn/p-mip/issues/4",
                "labels": [{"color": "fff"}, {"name": "enhancement"}],
                "assignees": None,
                "milestone": None,
                "body": "Details body.",
                "comments": [],
            }
        ]

    monkeypatch.setattr(cmd_get, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(
        repo="glnnlhmn/p-mip",
        list_issues=True,
        details=True,
        stream=out,
    )

    # Assert
    assert code == 0
    assert "comments" in seen_args[0][-1]
    issue = parse_json_stream(out)["data"]["issues"][0]
    assert issue["labels"] == ["enhancement"]
    assert issue["assignees"] == []
    assert issue["milestone"] is None
    assert issue["body"] == "Details body."


@pytest.mark.unit
def test_sprint_summary_counts_open_closed_todo_blocked(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify -p 5 -s 1 returns summary counts scoped to numeric Sprint 1."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        _make_item_list_gh_stub(sample_multi_repo_project_items),
    )
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(
        project_number=5,
        sprint=1,
        list_issues=False,
        stream=out,
    )

    # Assert
    assert code == 0
    data = parse_json_stream(out)["data"]
    assert data["sprint"] == 1
    assert data["summary"] == {
        "open": 1,
        "closed": 1,
        "todo": 1,
        "blocked": 1,
    }
    assert "issues" not in data


@pytest.mark.unit
def test_sprint_with_issues_filters_list_and_summary(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify -p 5 -s 1 -I returns both open and closed issues scoped to Sprint 1."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        _make_item_list_gh_stub(sample_multi_repo_project_items),
    )
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(
        project_number=5,
        sprint=1,
        list_issues=True,
        stream=out,
    )

    # Assert
    assert code == 0
    data = parse_json_stream(out)["data"]
    assert data["summary"] == {
        "open": 1,
        "closed": 1,
        "todo": 1,
        "blocked": 1,
    }
    assert len(data["issues"]) == 2
    assert {issue["state"] for issue in data["issues"]} == {"open", "closed"}
    assert all(issue["sprint"] == 1 for issue in data["issues"])


@pytest.mark.unit
def test_single_issue_base_returns_core_fields(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify -r glnnlhmn/p-mip -i 4 returns core issue fields."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        lambda _args: {
            "number": 4,
            "title": "Query open issues",
            "state": "OPEN",
            "url": "https://github.com/glnnlhmn/p-mip/issues/4",
        },
    )
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(
        repo="glnnlhmn/p-mip",
        issue_number=4,
        details=False,
        stream=out,
    )

    # Assert
    assert code == 0
    issue = parse_json_stream(out)["data"]["issue"]
    assert issue["number"] == 4
    assert issue["title"] == "Query open issues"
    assert issue["state"] == "open"
    assert "body" not in issue
    assert "comments" not in issue


@pytest.mark.unit
def test_single_issue_with_details_includes_body_and_comments(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify -r -i 4 -d expands labels, assignees, milestone, body, comments."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        lambda _args: {
            "number": 4,
            "title": "Query open issues",
            "state": "OPEN",
            "url": "https://github.com/glnnlhmn/p-mip/issues/4",
            "labels": [{"name": "enhancement"}],
            "assignees": [{"login": "glnnlhmn"}],
            "milestone": {"title": "First Light"},
            "body": "Full issue description.",
            "comments": [{"author": {"login": "glnnlhmn"}, "body": "Ready."}],
        },
    )
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(
        repo="glnnlhmn/p-mip",
        issue_number=4,
        details=True,
        stream=out,
    )

    # Assert
    assert code == 0
    issue = parse_json_stream(out)["data"]["issue"]
    assert issue["labels"] == ["enhancement"]
    assert issue["assignees"] == ["glnnlhmn"]
    assert issue["milestone"] == "First Light"
    assert issue["body"] == "Full issue description."
    assert len(issue["comments"]) == 1


@pytest.mark.unit
def test_project_issues_with_details_includes_extra_fields(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify -p 5 -I -d expands labels, assignees, milestone, body, comments."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        _make_item_list_gh_stub(sample_multi_repo_project_items),
    )
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(
        project_number=5,
        list_issues=True,
        details=True,
        stream=out,
    )

    # Assert
    assert code == 0
    issues = parse_json_stream(out)["data"]["issues"]
    p_mip_4 = next(i for i in issues if i["number"] == 4)
    assert p_mip_4["labels"] == ["enhancement", "blocked"]
    assert p_mip_4["assignees"] == ["glnnlhmn"]
    assert p_mip_4["milestone"] == "First Light"
    assert p_mip_4["status"] == "Todo"
    assert p_mip_4["state"] == "open"
    assert p_mip_4["body"] == "Implement -I, -s, -i, -r."
    assert len(p_mip_4["comments"]) == 1


@pytest.mark.unit
def test_project_issues_include_populated_custom_fields(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-46 (Issue #34): -p 5 -I maps exact gh custom field keys."""
    # Arrange
    items = [
        {
            "id": "PVTI_34",
            "status": "Todo",
            "sprint": 3,
            "sequence": 1,
            "lOE (hrs)": 2.5,
            "actual (hrs)": 1.5,
            "target Date": "2026-12-31",
            "priority": "High",
            "content": {
                "number": 34,
                "repository": "glnnlhmn/p-mip",
                "title": "Include project custom fields",
                "state": "OPEN",
                "type": "Issue",
            },
        }
    ]
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", _make_item_list_gh_stub(items))
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, list_issues=True, stream=out)

    # Assert
    assert code == 0
    issue = parse_json_stream(out)["data"]["issues"][0]
    assert issue["sequence"] == 1
    assert issue["loe_hrs"] == 2.5
    assert issue["actual_hrs"] == 1.5
    assert issue["target_date"] == "2026-12-31"
    assert issue["priority"] == "High"


@pytest.mark.unit
def test_sprint_issues_include_custom_fields_open_and_closed(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-48 (Issue #34): -p 5 -s 3 -I includes custom fields on open & closed."""
    # Arrange
    items = [
        {
            "id": "PVTI_34",
            "status": "In Progress",
            "sprint": 3,
            "sequence": 1,
            "lOE (hrs)": 3.0,
            "actual (hrs)": 1.0,
            "target Date": "2026-12-31",
            "priority": "High",
            "content": {
                "number": 34,
                "repository": "glnnlhmn/p-mip",
                "title": "Open sprint item",
                "state": "OPEN",
                "type": "Issue",
            },
        },
        {
            "id": "PVTI_24",
            "status": "Done",
            "sprint": 3,
            "sequence": 2,
            "priority": "Medium",
            "content": {
                "number": 24,
                "repository": "glnnlhmn/p-mip",
                "title": "Closed sprint item",
                "state": "CLOSED",
                "type": "Issue",
            },
        },
    ]
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", _make_item_list_gh_stub(items))
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, sprint=3, list_issues=True, stream=out)

    # Assert
    assert code == 0
    issues = {i["number"]: i for i in parse_json_stream(out)["data"]["issues"]}
    open_item = issues[34]
    assert open_item["sequence"] == 1
    assert open_item["loe_hrs"] == 3.0
    assert open_item["actual_hrs"] == 1.0
    assert open_item["target_date"] == "2026-12-31"
    assert open_item["priority"] == "High"

    closed_item = issues[24]
    assert closed_item["sequence"] == 2
    assert closed_item["priority"] == "Medium"
    assert closed_item["loe_hrs"] is None
    assert closed_item["actual_hrs"] is None
    assert closed_item["target_date"] is None


@pytest.mark.unit
def test_project_issues_with_details_include_custom_fields(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-50 (Issue #34): -p 5 -I -d keeps custom fields with -d metadata."""
    # Arrange
    items = [
        {
            "id": "PVTI_34",
            "status": "Todo",
            "sprint": 3,
            "sequence": 1,
            "lOE (hrs)": 2.5,
            "actual (hrs)": 1.5,
            "target Date": "2026-12-31",
            "priority": "High",
            "labels": ["enhancement", "cli"],
            "assignees": ["glnnlhmn"],
            "milestone": {"title": "First Light"},
            "content": {
                "number": 34,
                "repository": "glnnlhmn/p-mip",
                "title": "Include project custom fields",
                "state": "OPEN",
                "body": "Body text.",
                "comments": [{"body": "Note"}],
                "type": "Issue",
            },
        }
    ]
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", _make_item_list_gh_stub(items))
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(
        project_number=5,
        list_issues=True,
        details=True,
        stream=out,
    )

    # Assert
    assert code == 0
    issue = parse_json_stream(out)["data"]["issues"][0]
    assert issue["sequence"] == 1
    assert issue["loe_hrs"] == 2.5
    assert issue["actual_hrs"] == 1.5
    assert issue["target_date"] == "2026-12-31"
    assert issue["priority"] == "High"
    assert issue["labels"] == ["enhancement", "cli"]
    assert issue["assignees"] == ["glnnlhmn"]
    assert issue["milestone"] == "First Light"
    assert issue["body"] == "Body text."
    assert len(issue["comments"]) == 1


@pytest.mark.unit
def test_sprint_issues_with_details_include_custom_fields(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-51 (Issue #34): -p 5 -s 3 -I -d keeps custom fields with -d metadata."""
    # Arrange
    items = [
        {
            "id": "PVTI_34",
            "status": "Todo",
            "sprint": 3,
            "sequence": 1,
            "lOE (hrs)": 2.5,
            "actual (hrs)": 1.5,
            "target Date": "2026-12-31",
            "priority": "High",
            "labels": ["enhancement", "cli"],
            "assignees": ["glnnlhmn"],
            "milestone": {"title": "First Light"},
            "content": {
                "number": 34,
                "repository": "glnnlhmn/p-mip",
                "title": "Include project custom fields",
                "state": "OPEN",
                "body": "Sprint body text.",
                "comments": [{"body": "Sprint note"}],
                "type": "Issue",
            },
        }
    ]
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", _make_item_list_gh_stub(items))
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(
        project_number=5,
        sprint=3,
        list_issues=True,
        details=True,
        stream=out,
    )

    # Assert
    assert code == 0
    issue = parse_json_stream(out)["data"]["issues"][0]
    assert issue["sequence"] == 1
    assert issue["loe_hrs"] == 2.5
    assert issue["actual_hrs"] == 1.5
    assert issue["target_date"] == "2026-12-31"
    assert issue["priority"] == "High"
    assert issue["labels"] == ["enhancement", "cli"]
    assert issue["assignees"] == ["glnnlhmn"]
    assert issue["milestone"] == "First Light"
    assert issue["body"] == "Sprint body text."
    assert len(issue["comments"]) == 1


# ------------------------------------------------------------------------------
# GROUP 3: Edge Cases & Boundary Conditions
# Note: Only closed projects, missing readme/items, Unicode text, empty sprint
# filter, draft items without repo, empty repo issue list, state hydration,
# and missing/malformed Project V2 custom fields (Issue #34: TC-47, TC-49).
# ------------------------------------------------------------------------------


@pytest.mark.regression
def test_list_projects_empty_when_only_closed(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify -P prints nothing when owner has only closed projects."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        lambda _args: {"projects": [{"number": 1, "title": "Old", "closed": True}]},
    )
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(list_projects=True, stream=out)

    # Assert
    assert code == 0
    assert out.getvalue() == ""


@pytest.mark.regression
def test_single_project_details_empty_readme_and_zero_items(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify -p <NUM> -d handles missing readme and zero items cleanly."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)

    def _fake_run_gh_json(args: list[str]) -> dict[str, object]:
        if args[1] == "view":
            return {"number": 5, "title": "Empty"}
        if args[1] == "field-list":
            return {"fields": []}
        return {"items": []}

    monkeypatch.setattr(cmd_get, "run_gh_json", _fake_run_gh_json)
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, details=True, stream=out)

    # Assert
    assert code == 0
    data = parse_json_stream(out)["data"]
    assert data["readme"] == ""
    assert data["description"] == ""
    assert data["summary"] == {
        "open": 0,
        "closed": 0,
        "todo": 0,
        "backlog": 0,
        "blocked": 0,
    }


@pytest.mark.regression
def test_list_projects_unicode_title_and_description(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify -P preserves Unicode characters in CSV output."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        lambda _args: {
            "projects": [
                {
                    "number": 7,
                    "title": "Café 🚀",
                    "shortDescription": "naïve",
                    "closed": False,
                }
            ]
        },
    )
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(list_projects=True, stream=out)

    # Assert
    assert code == 0
    assert out.getvalue().strip() == "7, Café 🚀, naïve"


@pytest.mark.regression
def test_sprint_with_no_matching_items_returns_zero_counts(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify -p 5 -s 99 -I returns empty issues and zeroed summary counts."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        _make_item_list_gh_stub(sample_multi_repo_project_items),
    )
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(
        project_number=5,
        sprint=99,
        list_issues=True,
        stream=out,
    )

    # Assert
    assert code == 0
    data = parse_json_stream(out)["data"]
    assert data["issues"] == []
    assert data["summary"] == {"open": 0, "closed": 0, "todo": 0, "blocked": 0}


@pytest.mark.regression
def test_project_issues_skips_draft_items_without_repo(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify -p 5 -I skips draft items lacking repository without crashing."""
    # Arrange
    items = [
        {"status": "Todo", "sprint": 1, "content": {"title": "Draft only"}},
        *sample_multi_repo_project_items,
    ]
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", _make_item_list_gh_stub(items))
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, list_issues=True, stream=out)

    # Assert
    assert code == 0
    issues = parse_json_stream(out)["data"]["issues"]
    assert all(issue["repo"] for issue in issues)
    assert all(issue["state"] == "open" for issue in issues)


@pytest.mark.regression
def test_repo_issues_empty_list(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify -r glnnlhmn/p-mip -I returns empty issues list cleanly."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", lambda _args: [])
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(repo="glnnlhmn/p-mip", list_issues=True, stream=out)

    # Assert
    assert code == 0
    assert parse_json_stream(out)["data"]["issues"] == []


@pytest.mark.regression
def test_project_item_state_hydrated_from_repo_issue_list(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-41 (Issue #21): live item-list without state hydrates from repo."""
    # Arrange
    items = [
        {
            "id": "PVTI_21",
            "status": "Todo",
            "sprint": 2,
            "content": {
                "number": 21,
                "repository": "glnnlhmn/p-mip",
                "title": "Empty state",
                "type": "Issue",
            },
        },
        {
            "id": "PVTI_20",
            "status": "Done",
            "sprint": 2,
            "content": {
                "number": 20,
                "repository": "glnnlhmn/p-mip",
                "title": "UTF-8 fix",
                "type": "Issue",
            },
        },
    ]
    repo_states = {
        "glnnlhmn/p-mip": [
            {"number": 21, "state": "OPEN"},
            {"number": 20, "state": "CLOSED"},
        ]
    }
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        _make_item_list_gh_stub(items, repo_states),
    )
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, sprint=2, list_issues=True, stream=out)

    # Assert
    assert code == 0
    issues = parse_json_stream(out)["data"]["issues"]
    states = {issue["number"]: issue["state"] for issue in issues}
    assert states == {20: "closed", 21: "open"}
    assert cmd_get._item_state({"content": {}}, {}) == ""


@pytest.mark.regression
def test_project_and_sprint_summary_counts_nonzero_from_repo_state(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_project_view: dict[str, Any],
    sample_project_fields_list: list[dict[str, Any]],
) -> None:
    """Verify TC-42 (Issue #22): -p -d and -p -s report non-zero open/closed counts."""
    # Arrange
    items = [
        {
            "id": "PVTI_1",
            "status": "Todo",
            "sprint": 2,
            "labels": ["blocked"],
            "content": {"number": 21, "repository": "glnnlhmn/p-mip", "type": "Issue"},
        },
        {
            "id": "PVTI_2",
            "status": "Done",
            "sprint": 2,
            "labels": [],
            "content": {"number": 20, "repository": "glnnlhmn/p-mip", "type": "Issue"},
        },
    ]
    repo_states = {
        "glnnlhmn/p-mip": [
            {"number": 21, "state": "OPEN"},
            {"number": 20, "state": "CLOSED"},
        ]
    }
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[1] == "view":
            return sample_project_view
        if args[1] == "field-list":
            return {"fields": sample_project_fields_list}
        return _make_item_list_gh_stub(items, repo_states)(args)

    monkeypatch.setattr(cmd_get, "run_gh_json", _fake_gh)
    out_proj = io.StringIO()
    out_sprint = io.StringIO()

    # Act
    code_proj = cmd_get.run_get(project_number=5, details=True, stream=out_proj)
    code_sprint = cmd_get.run_get(
        project_number=5,
        sprint=2,
        list_issues=True,
        stream=out_sprint,
    )

    # Assert
    assert code_proj == 0
    assert code_sprint == 0
    assert parse_json_stream(out_proj)["data"]["summary"] == {
        "open": 1,
        "closed": 1,
        "todo": 1,
        "backlog": 0,
        "blocked": 1,
    }
    assert parse_json_stream(out_sprint)["data"]["summary"] == {
        "open": 1,
        "closed": 1,
        "todo": 1,
        "blocked": 1,
    }


@pytest.mark.regression
def test_project_item_status_done_with_open_repo_state(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-43: board status 'Done' stays distinct from repo state 'open'."""
    # Arrange
    items = [
        {
            "id": "PVTI_6",
            "status": "Done",
            "sprint": 2,
            "content": {"number": 6, "repository": "glnnlhmn/p-mip", "type": "Issue"},
        }
    ]
    repo_states = {"glnnlhmn/p-mip": [{"number": 6, "state": "OPEN"}]}
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        _make_item_list_gh_stub(items, repo_states),
    )
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, sprint=2, list_issues=True, stream=out)

    # Assert
    assert code == 0
    data = parse_json_stream(out)["data"]
    assert data["issues"][0]["status"] == "Done"
    assert data["issues"][0]["state"] == "open"
    assert data["summary"]["open"] == 1
    assert data["summary"]["closed"] == 0


@pytest.mark.regression
def test_project_state_hydration_fetches_once_per_repo_skips_drafts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify TC-44: fetches gh issue list once per unique repo and skips drafts."""
    # Arrange
    seen_repos: list[str] = []
    items = [
        {"id": "1", "content": {"number": 1, "repository": "owner/repo-a"}},
        {"id": "2", "content": {"number": 2, "repository": "owner/repo-a"}},
        {"id": "3", "content": {"number": 3, "repository": "owner/repo-b"}},
        {"id": "4", "content": {"title": "Draft item"}},
        {"id": "5", "content": {"number": True, "repository": "owner/repo-a"}},
    ]

    def _fake_gh(args: list[str]) -> Any:
        repo = args[args.index("--repo") + 1]
        seen_repos.append(repo)
        if repo == "owner/repo-a":
            return [
                {"number": 1, "state": "OPEN"},
                {"number": 2, "state": "CLOSED"},
                {"number": "bad", "state": "OPEN"},
                "not-a-dict",
            ]
        return [{"number": 3, "state": "OPEN"}]

    monkeypatch.setattr(cmd_get, "run_gh_json", _fake_gh)

    # Act
    state_map = cmd_get._build_state_map(items)

    # Assert
    assert seen_repos == ["owner/repo-a", "owner/repo-b"]
    assert state_map == {
        ("owner/repo-a", 1): "open",
        ("owner/repo-a", 2): "closed",
        ("owner/repo-b", 3): "open",
    }


@pytest.mark.regression
def test_project_issues_missing_custom_fields_default_none(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-47 (Issue #34): omitted/None custom fields normalize to None."""
    # Arrange
    items = [
        {
            "id": "PVTI_10",
            "status": "Todo",
            "sprint": 3,
            "content": {
                "number": 10,
                "repository": "glnnlhmn/p-mip",
                "title": "No custom fields",
                "state": "OPEN",
                "type": "Issue",
            },
        }
    ]
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", _make_item_list_gh_stub(items))
    out_proj = io.StringIO()
    out_sprint = io.StringIO()

    # Act
    code_proj = cmd_get.run_get(project_number=5, list_issues=True, stream=out_proj)
    code_sprint = cmd_get.run_get(
        project_number=5,
        sprint=3,
        list_issues=True,
        stream=out_sprint,
    )

    # Assert
    assert code_proj == 0
    assert code_sprint == 0
    for stream in (out_proj, out_sprint):
        issue = parse_json_stream(stream)["data"]["issues"][0]
        assert issue["sequence"] is None
        assert issue["loe_hrs"] is None
        assert issue["actual_hrs"] is None
        assert issue["target_date"] is None
        assert issue["priority"] is None


@pytest.mark.regression
def test_project_issues_malformed_hours_custom_fields_default_none(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-49 (Issue #34): non-numeric hours degrade safely to None."""
    # Arrange
    items = [
        {
            "id": "PVTI_34_BAD",
            "status": "Todo",
            "sprint": 3,
            "sequence": 1,
            "lOE (hrs)": "TBD",
            "actual (hrs)": True,
            "target Date": "2026-12-31",
            "priority": "High",
            "content": {
                "number": 34,
                "repository": "glnnlhmn/p-mip",
                "title": "Malformed hours",
                "state": "OPEN",
                "type": "Issue",
            },
        }
    ]
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", _make_item_list_gh_stub(items))
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, list_issues=True, stream=out)

    # Assert
    assert code == 0
    issue = parse_json_stream(out)["data"]["issues"][0]
    assert issue["loe_hrs"] is None
    assert issue["actual_hrs"] is None
    assert issue["sequence"] == 1
    assert issue["target_date"] == "2026-12-31"
    assert issue["priority"] == "High"


# ------------------------------------------------------------------------------
# GROUP 4: Error Handling, Rare Failures & CLI Guards
# Note: Conflicting flags, missing required scopes, non-positive bounds,
# ConfigError, gh error mapping, and unexpected JSON payload shapes.
# ------------------------------------------------------------------------------


@pytest.mark.regression
@pytest.mark.parametrize(
    ("list_projects", "project_number", "details"),
    INVALID_FLAG_CASES,
)
def test_invalid_flag_combinations_emit_error_envelope(
    list_projects: bool,
    project_number: int | None,
    details: bool,
) -> None:
    """Verify TC-19/TC-20: conflicting flags and non-positive numbers fail cleanly."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(
        list_projects=list_projects,
        project_number=project_number,
        details=details,
        err_stream=err,
    )

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
def test_config_error_maps_to_stderr_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify ConfigError during runtime config load emits CONFIG_INVALID."""

    # Arrange
    def _bad_cfg(_path: Path) -> OwnerConfig:
        raise ConfigError("missing config")

    monkeypatch.setattr(cmd_get, "load_runtime_config", _bad_cfg)
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(list_projects=True, err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
@pytest.mark.parametrize(("exc", "expected_code"), GH_ERROR_CASES)
def test_gh_errors_map_to_stderr_envelope(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    exc: Exception,
    expected_code: str,
) -> None:
    """Verify TC-21/TC-22: gh runtime failures emit structured stderr JSON errors."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)

    def _boom(_args: list[str]) -> Any:
        raise exc

    monkeypatch.setattr(cmd_get, "run_gh_json", _boom)
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == expected_code


@pytest.mark.regression
@pytest.mark.parametrize(
    ("list_projects", "project_number", "details", "bad_subcmd"),
    [
        pytest.param(True, None, False, "list", id="bad_project_list_shape"),
        pytest.param(False, 5, False, "view", id="bad_project_view_shape"),
        pytest.param(False, 5, False, "field-list", id="bad_field_list_shape"),
        pytest.param(False, 5, True, "item-list", id="bad_item_list_shape"),
    ],
)
def test_unexpected_gh_payload_shapes_emit_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_project_view: dict[str, Any],
    sample_project_fields_list: list[dict[str, Any]],
    list_projects: bool,
    project_number: int | None,
    details: bool,
    bad_subcmd: str,
) -> None:
    """Verify malformed gh JSON shapes raise GH_INVALID_JSON envelopes."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[1] == bad_subcmd:
            return ["not-a-dict"]
        if args[1] == "view":
            return sample_project_view
        if args[1] == "field-list":
            return {"fields": sample_project_fields_list}
        return {"items": []}

    monkeypatch.setattr(cmd_get, "run_gh_json", _fake_gh)
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(
        list_projects=list_projects,
        project_number=project_number,
        details=details,
        err_stream=err,
    )

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "GH_INVALID_JSON"


@pytest.mark.regression
def test_unexpected_issue_state_list_shape_emits_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-45: non-list JSON from gh issue list --state all raises GH_INVALID_JSON."""
    # Arrange
    items = [
        {
            "id": "PVTI_1",
            "status": "Todo",
            "sprint": 2,
            "content": {"number": 21, "repository": "glnnlhmn/p-mip", "type": "Issue"},
        }
    ]
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[:2] == ["project", "item-list"]:
            return {"items": items}
        return {"not": "a-list"}

    monkeypatch.setattr(cmd_get, "run_gh_json", _fake_gh)
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, sprint=2, list_issues=True, err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "GH_INVALID_JSON"


@pytest.mark.regression
@pytest.mark.parametrize("extra_kwargs", ISSUE4_P_CONFLICT_CASES)
def test_list_projects_rejects_issue4_flags(extra_kwargs: dict[str, Any]) -> None:
    """Verify -P combined with -I, -s, -i, or -r emits CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(list_projects=True, err_stream=err, **extra_kwargs)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
def test_issue_number_requires_repo_flag() -> None:
    """Verify -i 4 without -r emits CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(issue_number=4, err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
def test_sprint_requires_project_flag() -> None:
    """Verify -s 1 without -p emits CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(sprint=1, err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
@pytest.mark.parametrize("kwargs", ISSUE4_NON_POSITIVE_CASES)
def test_non_positive_sprint_or_issue_number_rejected(
    kwargs: dict[str, Any],
) -> None:
    """Verify non-positive -s or -i values emit CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(err_stream=err, **kwargs)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
def test_repo_and_project_mutually_exclusive() -> None:
    """Verify -p combined with -r emits CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(
        project_number=5,
        repo="glnnlhmn/p-mip",
        list_issues=True,
        err_stream=err,
    )

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
@pytest.mark.parametrize(
    ("kwargs", "bad_payload"),
    [
        pytest.param(
            {"repo": "glnnlhmn/p-mip", "list_issues": True},
            {"not": "a-list"},
            id="bad_repo_issue_list_shape",
        ),
        pytest.param(
            {"repo": "glnnlhmn/p-mip", "issue_number": 4},
            ["not-a-dict"],
            id="bad_single_issue_shape",
        ),
    ],
)
def test_unexpected_repo_or_issue_gh_payload_emits_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    kwargs: dict[str, Any],
    bad_payload: Any,
) -> None:
    """Verify malformed gh issue list/view payloads raise GH_INVALID_JSON."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", lambda _args: bad_payload)
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(err_stream=err, **kwargs)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "GH_INVALID_JSON"


# ------------------------------------------------------------------------------
# GROUP 6: Integrity & Invariants
# Note: Stdout-only guarantee with zero stray files created on disk.
# ------------------------------------------------------------------------------


@pytest.mark.integrity
def test_stdout_only_creates_no_files(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    tmp_path: Path,
) -> None:
    """Verify -P writes strictly to stdout without creating stray files."""
    # Arrange
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", lambda _args: {"projects": []})
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(list_projects=True, stream=out)

    # Assert
    assert code == 0
    assert list(tmp_path.iterdir()) == []
