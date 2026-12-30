"""Path: tests/test_commands/test_branches.py

Offline unit, regression, and integrity tests for ``p_mip.commands.branches``.

Operational Role:
 Verifies the read-only ``mip branches`` command handler across multi-repo
 project snapshots (``-p <NUM>``) and single-repository queries
 (``-r <owner/repo>``), with plain-text stdout (no JSON envelope) and
 ``-d`` / ``--details`` state annotations (``active``, ``merged``, ``closed``).
 Uses shared fixtures and helpers from ``tests/conftest.py`` to enforce
 deterministic sorting, deduplication across live branches and PR history,
 defensive flag/type/format and payload-shape guards, and zero stray file
 output.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest

from p_mip.commands import branches as cmd_branches
from p_mip.config import ConfigError, OwnerConfig
from p_mip.errors import GhApiError, GhInvalidJsonError, GhNotFoundError
from tests.conftest import parse_json_stream

__version__ = "1.0.0+build.3"

# ------------------------------------------------------------------------------
# Module-Level Parameter Sets (Guard & Rare Cases)
# ------------------------------------------------------------------------------

GH_ERROR_CASES = [
    pytest.param(
        GhNotFoundError("gh missing"),
        "GH_NOT_FOUND",
        id="TC-12_gh_not_found",
    ),
    pytest.param(
        GhApiError("gh failed"),
        "GH_API_ERROR",
        id="TC-12_gh_api_error",
    ),
    pytest.param(
        GhInvalidJsonError("bad json"),
        "GH_INVALID_JSON",
        id="TC-12_gh_invalid_json",
    ),
]

INVALID_PROJECT_CASES = [
    pytest.param(0, id="TC-18_project_zero"),
    pytest.param(-1, id="TC-18_project_neg_one"),
    pytest.param(-5, id="TC-18_project_neg_five"),
    pytest.param("5", id="TC-18_project_str_digits"),
    pytest.param("abc", id="TC-18_project_str_alpha"),
    pytest.param(5.5, id="TC-18_project_float"),
    pytest.param(True, id="TC-18_project_bool_true"),
    pytest.param(False, id="TC-18_project_bool_false"),
]

INVALID_REPO_CASES = [
    pytest.param("", id="TC-19_repo_empty"),
    pytest.param("   ", id="TC-19_repo_whitespace"),
    pytest.param("p-mip", id="TC-19_repo_missing_slash"),
    pytest.param("/p-mip", id="TC-19_repo_missing_owner"),
    pytest.param("glnnlhmn/", id="TC-19_repo_missing_name"),
    pytest.param("a/b/c", id="TC-19_repo_extra_slash"),
    pytest.param(123, id="TC-19_repo_int"),
    pytest.param(1.5, id="TC-19_repo_float"),
    pytest.param(True, id="TC-19_repo_bool_true"),
    pytest.param(False, id="TC-19_repo_bool_false"),
]

BAD_BRANCHES_PAYLOAD_CASES = [
    pytest.param({"not": "a-list"}, id="TC-14_branches_not_list"),
    pytest.param([{"protected": True}], id="TC-14_branch_missing_name"),
    pytest.param([{"name": 123}], id="TC-14_branch_name_not_str"),
    pytest.param(["not-a-dict"], id="TC-14_branch_entry_not_dict"),
]

BAD_PR_PAYLOAD_CASES = [
    pytest.param({"not": "a-list"}, id="TC-14b_prs_not_list"),
    pytest.param(["not-a-dict"], id="TC-14b_pr_entry_not_dict"),
]

NOT_FOUND_CASES = [
    pytest.param({"project_number": 999}, id="TC-20_project_404"),
    pytest.param({"repo": "glnnlhmn/does-not-exist"}, id="TC-20_repo_404"),
]


# ------------------------------------------------------------------------------
# GROUP 1: Smoke & Primary Entrypoints
# Note: Plain-text happy paths for -p <NUM>, -r <owner/repo>, and -d details.
# ------------------------------------------------------------------------------


@pytest.mark.smoke
@pytest.mark.unit
def test_project_branches_lists_all_linked_repos(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify TC-01: -p 5 prints multi-repo plain text with headers and blank separator."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[:2] == ["project", "item-list"]:
            return {"items": sample_multi_repo_project_items}
        if args[1] == "repos/glnnlhmn/crisp-ci/branches":
            return [{"name": "main"}, {"name": "prism"}]
        if args[1] == "repos/glnnlhmn/p-mip/branches":
            return [{"name": "main"}, {"name": "aperture"}]
        if args[:2] == ["pr", "list"]:
            return []
        raise AssertionError(f"Unexpected gh call: {args}")

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(project_number=5, stream=out)

    # Assert
    assert code == 0
    assert out.getvalue() == ("glnnlhmn/crisp-ci\nmain\nprism\n\nglnnlhmn/p-mip\naperture\nmain\n")


@pytest.mark.smoke
@pytest.mark.unit
def test_repo_branches_filters_single_repo(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-02: -r queries live branches and PR history and prints bare names."""
    # Arrange
    seen_args: list[list[str]] = []
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        seen_args.append(list(args))
        if args[0] == "api":
            return [{"name": "main"}, {"name": "photon"}]
        return [{"headRefName": "laser", "state": "MERGED"}]

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code == 0
    assert seen_args == [
        ["api", "repos/glnnlhmn/p-mip/branches", "--paginate"],
        [
            "pr",
            "list",
            "--repo",
            "glnnlhmn/p-mip",
            "--state",
            "all",
            "--limit",
            "200",
            "--json",
            "headRefName,state",
        ],
    ]
    assert out.getvalue() == "laser\nmain\nphoton\n"


# ------------------------------------------------------------------------------
# GROUP 2: Core Logic & Happy Paths
# Note: Repo deduplication, plain-text stdout invariant, and -d details mode.
# ------------------------------------------------------------------------------


@pytest.mark.unit
def test_project_branches_deduplicates_repos(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify TC-03: repeated project items referencing the same repo query once."""
    # Arrange
    api_calls: list[str] = []
    pr_calls: list[str] = []
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[:2] == ["project", "item-list"]:
            return {"items": sample_multi_repo_project_items}
        if args[0] == "api":
            api_calls.append(args[1])
            return [{"name": "main"}]
        pr_calls.append(args[3])
        return []

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(project_number=5, stream=out)

    # Assert
    assert code == 0
    assert api_calls == [
        "repos/glnnlhmn/crisp-ci/branches",
        "repos/glnnlhmn/p-mip/branches",
    ]
    assert pr_calls == ["glnnlhmn/crisp-ci", "glnnlhmn/p-mip"]


@pytest.mark.unit
def test_branches_emits_plain_text_never_json_envelope(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-04: stdout never contains a JSON envelope."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_branches,
        "run_gh_json",
        lambda args: [{"name": "main"}] if args[0] == "api" else [],
    )
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code == 0
    raw = out.getvalue()
    assert raw == "main\n"
    assert "{" not in raw
    assert '"meta"' not in raw
    assert '"repos"' not in raw


@pytest.mark.unit
def test_repo_branches_details_shows_active_merged_closed(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify -d includes active, merged, and closed states for a single repo."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[0] == "api":
            return [{"name": "main"}, {"name": "corona"}]
        return [
            {"headRefName": "laser", "state": "MERGED"},
            {"headRefName": "old-spike", "state": "CLOSED"},
        ]

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", details=True, stream=out)

    # Assert
    assert code == 0
    assert out.getvalue() == ("corona  active\nlaser  merged\nmain  active\nold-spike  closed\n")


@pytest.mark.unit
def test_project_branches_details_multi_repo_keeps_headers(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify -d with multiple repos keeps owner/repo headers and blank separator."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[:2] == ["project", "item-list"]:
            return {"items": sample_multi_repo_project_items}
        if args[1] == "repos/glnnlhmn/crisp-ci/branches":
            return [{"name": "main"}]
        if args[1] == "repos/glnnlhmn/p-mip/branches":
            return [{"name": "main"}]
        if args[:2] == ["pr", "list"] and args[3] == "glnnlhmn/crisp-ci":
            return [{"headRefName": "prism", "state": "MERGED"}]
        return [{"headRefName": "aperture", "state": "CLOSED"}]

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(project_number=5, details=True, stream=out)

    # Assert
    assert code == 0
    assert out.getvalue() == (
        "glnnlhmn/crisp-ci\n"
        "main  active\n"
        "prism  merged\n"
        "\n"
        "glnnlhmn/p-mip\n"
        "aperture  closed\n"
        "main  active\n"
    )


@pytest.mark.unit
def test_branch_deduplication_prefers_active_then_merged_then_closed(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify live branch stays active even with merged PR; merged beats closed."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[0] == "api":
            return [{"name": "main"}, {"name": "still-live"}]
        return [
            {"headRefName": "still-live", "state": "MERGED"},
            {"headRefName": "still-live", "state": "CLOSED"},
            {"headRefName": "reworked", "state": "CLOSED"},
            {"headRefName": "reworked", "state": "MERGED"},
            {"headRefName": "abandoned", "state": "CLOSED"},
            {"headRefName": "", "state": "MERGED"},
            {"headRefName": None, "state": "CLOSED"},
        ]

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", details=True, stream=out)

    # Assert
    assert code == 0
    assert out.getvalue() == (
        "abandoned  closed\nmain  active\nreworked  merged\nstill-live  active\n"
    )


@pytest.mark.regression
def test_branch_deduplication_keeps_merged_when_followed_by_closed(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify a subsequent closed PR does not overwrite an existing merged or closed state."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[0] == "api":
            return [{"name": "main"}]
        return [
            {"headRefName": "shipped", "state": "MERGED"},
            {"headRefName": "shipped", "state": "CLOSED"},
            {"headRefName": "abandoned", "state": "CLOSED"},
            {"headRefName": "abandoned", "state": "CLOSED"},
        ]

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", details=True, stream=out)

    # Assert
    assert code == 0
    assert out.getvalue() == ("abandoned  closed\nmain  active\nshipped  merged\n")


# ------------------------------------------------------------------------------
# GROUP 3: Edge Cases & Boundary Conditions
# Note: Single linked repo omits header, empty project/repo, special names,
# deterministic sorting, and repo whitespace trimming.
# ------------------------------------------------------------------------------


@pytest.mark.regression
def test_project_branches_skips_draft_items(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-05: drafts skipped; single linked repo omits owner/repo header."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[:2] == ["project", "item-list"]:
            return {
                "items": [
                    {"content": {"title": "Draft item without repo"}},
                    {"content": None},
                    {"content": {"repository": "glnnlhmn/p-mip"}},
                ]
            }
        if args[0] == "api":
            return [{"name": "main"}]
        return []

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(project_number=5, stream=out)

    # Assert
    assert code == 0
    assert out.getvalue() == "main\n"


@pytest.mark.regression
def test_project_branches_empty_when_no_linked_repos(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-06: empty project or draft-only items emit empty stdout."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_branches,
        "run_gh_json",
        lambda _args: {"items": [{"content": {"title": "Draft only"}}]},
    )
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(project_number=5, stream=out)

    # Assert
    assert code == 0
    assert out.getvalue() == ""


@pytest.mark.regression
def test_repo_branches_empty_list(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-07: empty remote branch list and empty PR history emit empty stdout."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_branches, "run_gh_json", lambda _args: [])
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code == 0
    assert out.getvalue() == ""


@pytest.mark.regression
def test_branches_preserves_special_branch_names(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-08: branch names with slashes, dots, hyphens, underscores stay intact."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_branches,
        "run_gh_json",
        lambda args: (
            [
                {"name": "feat/foo-bar"},
                {"name": "v1.0.0"},
                {"name": "release_2026"},
            ]
            if args[0] == "api"
            else []
        ),
    )
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code == 0
    assert out.getvalue() == "feat/foo-bar\nrelease_2026\nv1.0.0\n"


@pytest.mark.regression
def test_branches_sorted_deterministically(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-09: returned branch names are sorted deterministically."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_branches,
        "run_gh_json",
        lambda args: (
            [{"name": "zebra"}, {"name": "main"}, {"name": "aperture"}]
            if args[0] == "api"
            else [{"headRefName": "beta", "state": "MERGED"}]
        ),
    )
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code == 0
    assert out.getvalue() == "aperture\nbeta\nmain\nzebra\n"


@pytest.mark.regression
def test_repo_flag_strips_surrounding_whitespace(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-10: surrounding whitespace on repo is trimmed before querying gh."""
    # Arrange
    seen_args: list[list[str]] = []
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        seen_args.append(list(args))
        return [{"name": "main"}] if args[0] == "api" else []

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="  glnnlhmn/p-mip  ", stream=out)

    # Assert
    assert code == 0
    assert seen_args[0][1] == "repos/glnnlhmn/p-mip/branches"
    assert seen_args[1][3] == "glnnlhmn/p-mip"
    assert out.getvalue() == "main\n"


# ------------------------------------------------------------------------------
# GROUP 4: Error Handling, Rare Failures & Input Guards
# Note: ConfigError, gh error mapping, malformed payloads, flag conflicts,
# missing flags, invalid project/repo types and formats, and 404 handling.
# ------------------------------------------------------------------------------


@pytest.mark.regression
def test_config_error_maps_to_stderr_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify TC-11: ConfigError emits CONFIG_INVALID on stderr and exits 1."""

    # Arrange
    def _bad_cfg(_path: Path) -> OwnerConfig:
        raise ConfigError("missing config")

    monkeypatch.setattr(cmd_branches, "load_runtime_config", _bad_cfg)
    err = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", err_stream=err)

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
    """Verify TC-12: gh runtime failures emit structured stderr JSON error codes."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _boom(_args: list[str]) -> Any:
        raise exc

    monkeypatch.setattr(cmd_branches, "run_gh_json", _boom)
    err = io.StringIO()

    # Act
    code = cmd_branches.run_branches(project_number=5, err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == expected_code


@pytest.mark.regression
@pytest.mark.parametrize(
    "bad_payload",
    [
        pytest.param(["not-a-dict"], id="TC-13_items_not_dict"),
        pytest.param({"wrong_key": []}, id="TC-13_items_missing_key"),
    ],
)
def test_unexpected_project_items_payload_emits_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    bad_payload: Any,
) -> None:
    """Verify TC-13: malformed gh project item-list payload emits GH_INVALID_JSON."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_branches, "run_gh_json", lambda _args: bad_payload)
    err = io.StringIO()

    # Act
    code = cmd_branches.run_branches(project_number=5, err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "GH_INVALID_JSON"


@pytest.mark.regression
@pytest.mark.parametrize("bad_payload", BAD_BRANCHES_PAYLOAD_CASES)
def test_unexpected_branches_payload_emits_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    bad_payload: Any,
) -> None:
    """Verify TC-14: malformed gh api branches payload emits GH_INVALID_JSON."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_branches, "run_gh_json", lambda _args: bad_payload)
    err = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "GH_INVALID_JSON"


@pytest.mark.regression
@pytest.mark.parametrize("bad_payload", BAD_PR_PAYLOAD_CASES)
def test_unexpected_pr_list_payload_emits_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    bad_payload: Any,
) -> None:
    """Verify TC-14b: malformed gh pr list payload emits GH_INVALID_JSON."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_branches,
        "run_gh_json",
        lambda args: [{"name": "main"}] if args[0] == "api" else bad_payload,
    )
    err = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "GH_INVALID_JSON"


@pytest.mark.regression
def test_project_and_repo_mutually_exclusive() -> None:
    """Verify TC-16: providing both -p and -r emits CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_branches.run_branches(
        project_number=5,
        repo="glnnlhmn/p-mip",
        err_stream=err,
    )

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
def test_missing_primary_flag_rejected() -> None:
    """Verify TC-17: omitting both -p and -r emits CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_branches.run_branches(err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
@pytest.mark.parametrize("bad_project", INVALID_PROJECT_CASES)
def test_invalid_project_number_rejected(bad_project: Any) -> None:
    """Verify TC-18: non-positive ints, strings, floats, and bools emit CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_branches.run_branches(project_number=bad_project, err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
@pytest.mark.parametrize("bad_repo", INVALID_REPO_CASES)
def test_invalid_repo_format_rejected(bad_repo: Any) -> None:
    """Verify TC-19: non-strings and malformed owner/repo values emit CONFIG_INVALID."""
    # Arrange
    err = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo=bad_repo, err_stream=err)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "CONFIG_INVALID"


@pytest.mark.regression
@pytest.mark.parametrize("kwargs", NOT_FOUND_CASES)
def test_nonexistent_project_or_repo_maps_gh_api_error(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    kwargs: dict[str, Any],
) -> None:
    """Verify TC-20: remote 404 GhApiError emits GH_API_ERROR on stderr and exits 1."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _not_found(_args: list[str]) -> Any:
        raise GhApiError("HTTP 404: Not Found")

    monkeypatch.setattr(cmd_branches, "run_gh_json", _not_found)
    err = io.StringIO()

    # Act
    code = cmd_branches.run_branches(err_stream=err, **kwargs)

    # Assert
    assert code == 1
    assert parse_json_stream(err)["error"]["code"] == "GH_API_ERROR"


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
    """Verify TC-15: -p and -r write strictly to stdout without creating files."""
    # Arrange
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[:2] == ["project", "item-list"]:
            return {"items": []}
        if args[0] == "api":
            return [{"name": "main"}]
        return []

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code_proj = cmd_branches.run_branches(project_number=5, stream=out)
    code_repo = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code_proj == 0
    assert code_repo == 0
    assert list(tmp_path.iterdir()) == []
