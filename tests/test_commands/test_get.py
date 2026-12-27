"""Path: tests/test_commands/test_get.py

Offline unit, regression, and integrity tests for ``p_mip.commands.get``.

Operational Role:
 Verifies the read-only ``mip get`` command handlers across project listing
 (``-P``), single-project inspection (``-p``), project and repo issue queries
 (``-I``, ``-r``), numeric sprint filtering and summaries (``-s``), single-issue
 lookup (``-i``), and expanded detail output (``-d``). Uses shared fixtures and
 helpers from ``tests/conftest.py`` to enforce open-only CSV stdout for ``-P``,
 strict JSON envelopes for all other modes, defensive flag/bounds/payload-shape
 and error mapping, and zero stray file creation.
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

__version__ = "1.0.0+build.8"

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
    pytest.param({"list_issues": True}, id="TC-41_P_with_I"),
    pytest.param({"sprint": 1}, id="TC-41_P_with_s"),
    pytest.param({"issue_number": 4}, id="TC-41_P_with_i"),
    pytest.param({"repo": "glnnlhmn/p-mip"}, id="TC-41_P_with_r"),
]

ISSUE4_NON_POSITIVE_CASES = [
    pytest.param({"project_number": 5, "sprint": 0}, id="TC-44_sprint_zero"),
    pytest.param({"project_number": 5, "sprint": -1}, id="TC-44_sprint_negative"),
    pytest.param({"repo": "glnnlhmn/p-mip", "issue_number": 0}, id="TC-44_issue_zero"),
    pytest.param(
        {"repo": "glnnlhmn/p-mip", "issue_number": -2},
        id="TC-44_issue_negative",
    ),
]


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
def test_project_issues_returns_open_and_closed_sorted_by_repo(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify TC-31: -p 5 -I returns open and closed issues sorted by repo."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        lambda _args: {"items": sample_multi_repo_project_items},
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
    assert len(issues) == 3
    assert [i["repo"] for i in issues] == [
        "glnnlhmn/crisp-ci",
        "glnnlhmn/p-mip",
        "glnnlhmn/p-mip",
    ]
    assert issues[0]["state"] == "closed"
    assert issues[0]["status"] == "Done"
    assert issues[1]["state"] == "open"
    assert issues[1]["status"] == "Todo"
    assert "body" not in issues[0]
    assert "comments" not in issues[0]


# ------------------------------------------------------------------------------
# GROUP 2: Core Logic & Happy Paths
# Note: Single project (-p / -p -d), repo issues (-r -I / -r -I -d), sprint
# summaries (-p -s / -p -s -I), single issue (-r -i / -r -i -d), and -p -I -d.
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
    """Verify TC-32: -r <owner/repo> -I queries --state open and returns open issues."""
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
    """Verify TC-33: -p 5 -s 1 returns summary counts scoped to numeric Sprint 1."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        lambda _args: {"items": sample_multi_repo_project_items},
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
    """Verify TC-34: -p 5 -s 1 -I filters both summary and issues to Sprint 1."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        lambda _args: {"items": sample_multi_repo_project_items},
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
    assert all(issue["sprint"] == 1 for issue in data["issues"])


@pytest.mark.unit
def test_single_issue_base_returns_core_fields(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-35: -r glnnlhmn/p-mip -i 4 returns core issue fields."""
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
    """Verify TC-36: -r -i 4 -d expands labels, assignees, milestone, body, comments."""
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
    """Verify TC-37: -p 5 -I -d expands labels, assignees, milestone, body, comments."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        lambda _args: {"items": sample_multi_repo_project_items},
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


# ------------------------------------------------------------------------------
# GROUP 3: Edge Cases & Boundary Conditions
# Note: Only closed projects, missing readme/items, Unicode text, empty sprint
# filter, draft items without repo, and empty repo issue list.
# ------------------------------------------------------------------------------


@pytest.mark.regression
def test_list_projects_empty_when_only_closed(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-13: -P prints nothing when owner has only closed projects."""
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
    """Verify TC-15: -p <NUM> -d handles missing readme and zero items cleanly."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        lambda args: (
            {"number": 5, "title": "Empty"}
            if args[1] == "view"
            else {"fields": []}
            if args[1] == "field-list"
            else {"items": []}
        ),
    )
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
    """Verify TC-17: -P preserves Unicode characters in CSV output."""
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
    """Verify TC-38: -p 5 -s 99 -I returns empty issues and zeroed summary counts."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_get,
        "run_gh_json",
        lambda _args: {"items": sample_multi_repo_project_items},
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
    """Verify TC-39: -p 5 -I skips draft items lacking repository without crashing."""
    # Arrange
    items = [
        {"status": "Todo", "sprint": 1, "content": {"title": "Draft only"}},
        *sample_multi_repo_project_items,
    ]
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", lambda _args: {"items": items})
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(project_number=5, list_issues=True, stream=out)

    # Assert
    assert code == 0
    issues = parse_json_stream(out)["data"]["issues"]
    assert len(issues) == 3
    assert issues[0]["repo"] == "glnnlhmn/crisp-ci"


@pytest.mark.regression
def test_repo_issues_empty_list(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-40: -r glnnlhmn/p-mip -I returns empty issues list cleanly."""
    # Arrange
    monkeypatch.setattr(cmd_get, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_get, "run_gh_json", lambda _args: [])
    out = io.StringIO()

    # Act
    code = cmd_get.run_get(repo="glnnlhmn/p-mip", list_issues=True, stream=out)

    # Assert
    assert code == 0
    assert parse_json_stream(out)["data"]["issues"] == []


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
    """Verify TC-26: ConfigError during runtime config load emits CONFIG_INVALID."""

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
        pytest.param(True, None, False, "list", id="TC-27_bad_project_list_shape"),
        pytest.param(False, 5, False, "view", id="TC-28_bad_project_view_shape"),
        pytest.param(False, 5, False, "field-list", id="TC-29_bad_field_list_shape"),
        pytest.param(False, 5, True, "item-list", id="TC-30_bad_item_list_shape"),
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
    """Verify TC-27..TC-30: malformed gh JSON shapes raise GH_INVALID_JSON envelopes."""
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
@pytest.mark.parametrize("extra_kwargs", ISSUE4_P_CONFLICT_CASES)
def test_list_projects_rejects_issue4_flags(extra_kwargs: dict[str, Any]) -> None:
    """Verify TC-41: -P combined with -I, -s, -i, or -r emits CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(list_projects=True, err_stream=err, **extra_kwargs)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
def test_issue_number_requires_repo_flag() -> None:
    """Verify TC-42: -i 4 without -r emits CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(issue_number=4, err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
def test_sprint_requires_project_flag() -> None:
    """Verify TC-43: -s 1 without -p emits CONFIG_INVALID."""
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
    """Verify TC-44: non-positive -s or -i values emit CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_get.run_get(err_stream=err, **kwargs)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
def test_repo_and_project_mutually_exclusive() -> None:
    """Verify TC-45: -p combined with -r emits CONFIG_INVALID."""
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
            id="TC-46_bad_repo_issue_list_shape",
        ),
        pytest.param(
            {"repo": "glnnlhmn/p-mip", "issue_number": 4},
            ["not-a-dict"],
            id="TC-46_bad_single_issue_shape",
        ),
    ],
)
def test_unexpected_repo_or_issue_gh_payload_emits_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    kwargs: dict[str, Any],
    bad_payload: Any,
) -> None:
    """Verify TC-46: malformed gh issue list/view payloads raise GH_INVALID_JSON."""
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
    """Verify TC-25: -P writes strictly to stdout without creating stray files."""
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
