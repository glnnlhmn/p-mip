"""Path: tests/test_get.py

Offline unit, regression, and integrity tests for ``p_mip.commands.get``
(Issue #3: TC-01..TC-03, TC-13, TC-15, TC-17, TC-19..TC-30).

Operational Role:
 Verifies the read-only ``mip get -P`` and ``mip get -p <NUM> [-d]`` command
 handlers using shared ``parse_json_stream``, ``sample_owner``,
 ``sample_project_view``, and ``sample_project_fields_list`` fixtures/helpers
 from ``tests/conftest.py``. Enforces open-only comma-separated stdout output
 for ``-P``, strict JSON envelope output for ``-p`` (omitting ``readme`` and
 ``summary`` unless ``-d`` is set), ``open``/``closed``/``todo``/``backlog``/
 ``blocked`` summary counts under ``-d``, defensive flag/number, payload-shape,
 ``ConfigError``, and ``gh`` error mapping, and zero stray file creation.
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

__version__ = "1.0.0+build.5"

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


# ------------------------------------------------------------------------------
# GROUP 1: Smoke & Primary Entrypoints
# Note: End-to-end happy paths for -P (CSV stdout) and -p (JSON envelope).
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


# ------------------------------------------------------------------------------
# GROUP 2: Core Logic & Happy Paths
# Note: Single project metadata/fields without -d and expanded view with -d.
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
                    "skip-non-dict-item",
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


# ------------------------------------------------------------------------------
# GROUP 3: Edge Cases & Boundary Conditions
# Note: Only closed projects, missing readme/items, and Unicode text.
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


# ------------------------------------------------------------------------------
# GROUP 4: Error Handling, Rare Failures & CLI Guards
# Note: Conflicting flags, non-positive numbers, ConfigError, gh error mapping,
# and unexpected JSON payload shapes across all four fetch helpers.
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
