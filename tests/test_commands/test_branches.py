"""Path: tests/test_commands/test_branches.py

Offline unit, regression, and integrity tests for ``p_mip.commands.branches``.

Operational Role:
 Verifies the read-only ``mip branches`` command handler across multi-repo
 project snapshots (``-p <NUM>``) and single-repository queries
 (``-r <owner/repo>``). Uses shared fixtures and helpers from
 ``tests/conftest.py`` to enforce plain string branch names, deterministic
 sorting, deduplication, strict JSON envelopes, defensive flag/type/format
 and payload-shape guards (TC-01 through TC-20), and zero stray file output.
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

__version__ = "1.0.0+build.1"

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

NOT_FOUND_CASES = [
    pytest.param({"project_number": 999}, id="TC-20_project_404"),
    pytest.param({"repo": "glnnlhmn/does-not-exist"}, id="TC-20_repo_404"),
]


# ------------------------------------------------------------------------------
# GROUP 1: Smoke & Primary Entrypoints
# Note: End-to-end happy paths for -p <NUM> and -r <owner/repo>.
# ------------------------------------------------------------------------------


@pytest.mark.smoke
@pytest.mark.unit
def test_project_branches_lists_all_linked_repos(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify TC-01: -p 5 lists branches across linked repos sorted alphabetically."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[:2] == ["project", "item-list"]:
            return {"items": sample_multi_repo_project_items}
        if args[1] == "repos/glnnlhmn/crisp-ci/branches":
            return [{"name": "main"}, {"name": "prism"}]
        if args[1] == "repos/glnnlhmn/p-mip/branches":
            return [{"name": "main"}, {"name": "aperture"}]
        raise AssertionError(f"Unexpected gh call: {args}")

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(project_number=5, stream=out)

    # Assert
    assert code == 0
    payload = parse_json_stream(out)
    assert payload["data"]["repos"] == [
        {"repo": "glnnlhmn/crisp-ci", "branches": ["main", "prism"]},
        {"repo": "glnnlhmn/p-mip", "branches": ["aperture", "main"]},
    ]


@pytest.mark.smoke
@pytest.mark.unit
def test_repo_branches_filters_single_repo(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-02: -r glnnlhmn/p-mip queries only that repo via paginated gh api."""
    # Arrange
    seen_args: list[list[str]] = []
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        seen_args.append(list(args))
        return [{"name": "main"}, {"name": "photon"}]

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code == 0
    assert seen_args == [["api", "repos/glnnlhmn/p-mip/branches", "--paginate"]]
    assert parse_json_stream(out)["data"]["repos"] == [
        {"repo": "glnnlhmn/p-mip", "branches": ["main", "photon"]}
    ]


# ------------------------------------------------------------------------------
# GROUP 2: Core Logic & Happy Paths
# Note: Repository deduplication and standard JSON envelope contract.
# ------------------------------------------------------------------------------


@pytest.mark.unit
def test_project_branches_deduplicates_repos(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    sample_multi_repo_project_items: list[dict[str, Any]],
) -> None:
    """Verify TC-03: repeated project items referencing the same repo call gh api once."""
    # Arrange
    branch_calls: list[str] = []
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        if args[:2] == ["project", "item-list"]:
            return {"items": sample_multi_repo_project_items}
        branch_calls.append(args[1])
        return [{"name": "main"}]

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(project_number=5, stream=out)

    # Assert
    assert code == 0
    assert branch_calls == [
        "repos/glnnlhmn/crisp-ci/branches",
        "repos/glnnlhmn/p-mip/branches",
    ]


@pytest.mark.unit
def test_branches_emits_standard_json_envelope(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-04: output uses standard meta/data JSON envelope for branches."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_branches, "run_gh_json", lambda _args: [{"name": "main"}])
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code == 0
    payload = parse_json_stream(out)
    meta = payload["meta"]
    assert meta["command"] == "branches"
    assert meta["owner"] == sample_owner.name
    assert meta["owner_type"] == sample_owner.type
    assert meta["args"]["repo"] == "glnnlhmn/p-mip"
    assert "repos" in payload["data"]


# ------------------------------------------------------------------------------
# GROUP 3: Edge Cases & Boundary Conditions
# Note: Draft items, empty project/repo, special branch names, sorting, trimming.
# ------------------------------------------------------------------------------


@pytest.mark.regression
def test_project_branches_skips_draft_items(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-05: draft items missing content.repository are skipped cleanly."""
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
        return [{"name": "main"}]

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(project_number=5, stream=out)

    # Assert
    assert code == 0
    assert parse_json_stream(out)["data"]["repos"] == [
        {"repo": "glnnlhmn/p-mip", "branches": ["main"]}
    ]


@pytest.mark.regression
def test_project_branches_empty_when_no_linked_repos(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-06: empty project or draft-only items return data.repos == []."""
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
    assert parse_json_stream(out)["data"]["repos"] == []


@pytest.mark.regression
def test_repo_branches_empty_list(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-07: repo returning [] from gh api emits branches == []."""
    # Arrange
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(cmd_branches, "run_gh_json", lambda _args: [])
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code == 0
    assert parse_json_stream(out)["data"]["repos"] == [
        {"repo": "glnnlhmn/p-mip", "branches": []}
    ]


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
        lambda _args: [
            {"name": "feat/foo-bar"},
            {"name": "v1.0.0"},
            {"name": "release_2026"},
        ],
    )
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code == 0
    branches = parse_json_stream(out)["data"]["repos"][0]["branches"]
    assert branches == ["feat/foo-bar", "release_2026", "v1.0.0"]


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
        lambda _args: [{"name": "zebra"}, {"name": "main"}, {"name": "aperture"}],
    )
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code == 0
    branches = parse_json_stream(out)["data"]["repos"][0]["branches"]
    assert branches == ["aperture", "main", "zebra"]


@pytest.mark.regression
def test_repo_flag_strips_surrounding_whitespace(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
) -> None:
    """Verify TC-10: surrounding whitespace on repo is trimmed before querying gh api."""
    # Arrange
    seen_args: list[list[str]] = []
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)

    def _fake_gh(args: list[str]) -> Any:
        seen_args.append(list(args))
        return [{"name": "main"}]

    monkeypatch.setattr(cmd_branches, "run_gh_json", _fake_gh)
    out = io.StringIO()

    # Act
    code = cmd_branches.run_branches(repo="  glnnlhmn/p-mip  ", stream=out)

    # Assert
    assert code == 0
    assert seen_args[0][1] == "repos/glnnlhmn/p-mip/branches"
    assert parse_json_stream(out)["data"]["repos"][0]["repo"] == "glnnlhmn/p-mip"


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
    monkeypatch.setattr(
        cmd_branches,
        "run_gh_json",
        lambda args: (
            {"items": []}
            if args[:2] == ["project", "item-list"]
            else [{"name": "main"}]
        ),
    )
    out = io.StringIO()

    # Act
    code_proj = cmd_branches.run_branches(project_number=5, stream=out)
    code_repo = cmd_branches.run_branches(repo="glnnlhmn/p-mip", stream=out)

    # Assert
    assert code_proj == 0
    assert code_repo == 0
    assert list(tmp_path.iterdir()) == []
