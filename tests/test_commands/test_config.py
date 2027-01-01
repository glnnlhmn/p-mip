"""Path: tests/test_commands/test_config.py

Offline unit, regression, integration, and integrity tests for
``p_mip.commands.config`` (TC-01..TC-32, TC-35..TC-36).

Operational Role:
 Verifies the read-only ``mip config -p <NUM>`` diagnostic command using
 shared ``make_gh_runner`` and ``MUTATING_GH_TOKENS`` from ``tests/conftest.py``
 backed by JSON fixtures in ``tests/fixtures/``. Enforces required
 ``-p/--project`` CLI validation, ``gh`` binary/auth/scope checks, owner/type
 verification, project field & single-select option parity, linked-repository
 ``blocked`` label checks, minimal ``{"ok", "issues"}`` output payloads,
 short-circuit behavior for ``config`` and ``gh_cli`` failures, and zero
 mutating ``gh`` calls for 100% statement/branch coverage.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from p_mip.cli import main
from p_mip.commands.config import _run_gh, run_config
from tests.conftest import MUTATING_GH_TOKENS, load_json_fixture

__version__ = "1.0.0+build.8"

_VALID_ISSUE_SECTIONS = frozenset(
    {"config", "gh_cli", "gh_auth", "owner", "project", "fields", "repos", "labels"}
)

# ------------------------------------------------------------------------------
# Local Test Helpers
# ------------------------------------------------------------------------------


def _parse_stdout_json(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    """Parse the single JSON envelope emitted to stdout."""
    captured = capsys.readouterr()
    assert captured.out.strip() != ""
    payload: dict[str, Any] = json.loads(captured.out)
    return payload


def _make_failing_runner(
    base_runner: Callable[..., subprocess.CompletedProcess[str]],
    match_prefix: tuple[str, ...],
    *,
    stdout: str = "",
    stderr: str = "simulated failure",
    returncode: int = 1,
) -> Callable[..., subprocess.CompletedProcess[str]]:
    """Wrap a base gh runner so one command prefix returns a custom failure."""

    def _runner(
        cmd: list[str],
        **kwargs: Any,
    ) -> subprocess.CompletedProcess[str]:
        # Intercept only the target subcommand; delegate everything else to base.
        if tuple(cmd[: len(match_prefix)]) == match_prefix:
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=returncode,
                stdout=stdout,
                stderr=stderr,
            )
        return base_runner(cmd, **kwargs)

    return _runner


def _assert_data_contract(data: dict[str, Any], *, expected_ok: bool) -> None:
    """Assert the minimal ``{"ok", "issues"}`` schema contract on ``data``."""
    assert set(data.keys()) == {"ok", "issues"}
    assert data["ok"] is expected_ok
    assert isinstance(data["issues"], dict)
    for section, messages in data["issues"].items():
        assert section in _VALID_ISSUE_SECTIONS
        assert isinstance(messages, list)
        assert len(messages) > 0
        assert all(isinstance(msg, str) and msg for msg in messages)


# ------------------------------------------------------------------------------
# Module-Level Parameter Sets (1:1 Mapped to cmd_config Tab: TC-13..TC-24)
# ------------------------------------------------------------------------------

# Covers non-zero exit codes and malformed JSON for every gh subcommand.
GH_SUBCOMMAND_ERROR_CASES = [
    pytest.param(
        ("gh", "--version"),
        1,
        "",
        "version error",
        "gh_cli",
        id="TC-13_gh_version_nonzero",
    ),
    pytest.param(
        ("gh", "auth", "status"),
        1,
        "",
        "not logged in",
        "gh_auth",
        id="TC-14_gh_auth_status_nonzero",
    ),
    pytest.param(
        ("gh", "api"),
        1,
        "",
        "owner lookup failed",
        "owner",
        id="TC-15_gh_api_owner_nonzero",
    ),
    pytest.param(
        ("gh", "api"),
        0,
        "{not-json",
        "",
        "owner",
        id="TC-16_gh_api_owner_bad_json",
    ),
    pytest.param(
        ("gh", "project", "view"),
        1,
        "",
        "project not found",
        "project",
        id="TC-17_gh_project_view_nonzero",
    ),
    pytest.param(
        ("gh", "project", "view"),
        0,
        "{not-json",
        "",
        "project",
        id="TC-18_gh_project_view_bad_json",
    ),
    pytest.param(
        ("gh", "project", "field-list"),
        1,
        "",
        "field-list failed",
        "fields",
        id="TC-19_gh_field_list_nonzero",
    ),
    pytest.param(
        ("gh", "project", "field-list"),
        0,
        "{not-json",
        "",
        "fields",
        id="TC-20_gh_field_list_bad_json",
    ),
    pytest.param(
        ("gh", "project", "item-list"),
        1,
        "",
        "item-list failed",
        "repos",
        id="TC-21_gh_item_list_nonzero",
    ),
    pytest.param(
        ("gh", "project", "item-list"),
        0,
        "{not-json",
        "",
        "repos",
        id="TC-22_gh_item_list_bad_json",
    ),
    pytest.param(
        ("gh", "label", "list"),
        1,
        "",
        "label list failed",
        "labels",
        id="TC-23_gh_label_list_nonzero",
    ),
    pytest.param(
        ("gh", "label", "list"),
        0,
        "{not-json",
        "",
        "labels",
        id="TC-24_gh_label_list_bad_json",
    ),
]


# ------------------------------------------------------------------------------
# GROUP 1: Smoke & Primary Entrypoints
# Note: End-to-end happy path for read-only mip config -p <NUM>.
# ------------------------------------------------------------------------------


@pytest.mark.smoke
@pytest.mark.unit
def test_cmd_config_all_checks_pass(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-01: all read-only checks pass and emit ok=True with empty issues."""
    # Arrange
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner())

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 0
    _assert_data_contract(payload["data"], expected_ok=True)
    assert payload["data"] == {"ok": True, "issues": {}}


# ------------------------------------------------------------------------------
# GROUP 2: Core Logic & Happy Paths
# Note: Linked-repository blocked labels, extra fields, and clean-pass omission.
# ------------------------------------------------------------------------------


@pytest.mark.unit
def test_cmd_config_verifies_blocked_label_across_linked_repos(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-03: blocked label is checked across every linked repository."""
    # Arrange
    recorded: list[list[str]] = []
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner(recorded_cmds=recorded))

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 0
    assert payload["data"] == {"ok": True, "issues": {}}
    checked_repos = {
        cmd[cmd.index("--repo") + 1] for cmd in recorded if cmd[:3] == ["gh", "label", "list"]
    }
    assert checked_repos == {"glnnlhmn/p-mip", "glnnlhmn/crisp-ci"}


@pytest.mark.unit
def test_cmd_config_extra_fields_do_not_fail(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-04: extra live project fields are ignored and omitted on clean pass."""
    # Arrange: append an extra field not declared in p_mip.schema.toml.
    fields_with_extra = load_json_fixture("project_fields.json")
    fields_with_extra["fields"].append({"name": "Custom Note", "dataType": "TEXT"})

    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner(fields_payload=fields_with_extra))

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 0
    assert payload["data"] == {"ok": True, "issues": {}}


@pytest.mark.unit
def test_cmd_config_clean_pass_omits_passing_sections(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-29: clean pass emits only ok=True and issues={} with no checks/errors."""
    # Arrange
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner())

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    data = payload["data"]
    assert exit_code == 0
    assert set(data.keys()) == {"ok", "issues"}
    assert "checks" not in data
    assert "errors" not in data
    assert data["ok"] is True
    assert data["issues"] == {}


# ------------------------------------------------------------------------------
# GROUP 3: Edge Cases & Boundary Conditions
# Note: read:project scope acceptance, single-select drift, and draft items.
# ------------------------------------------------------------------------------


@pytest.mark.regression
def test_cmd_config_accepts_read_project_scope(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-05: read:project satisfies the read-only auth scope check."""
    # Arrange: use read:project instead of full project scope.
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(
        "subprocess.run",
        make_gh_runner(auth_scopes="read:project, repo"),
    )

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 0
    assert payload["data"] == {"ok": True, "issues": {}}


@pytest.mark.regression
def test_cmd_config_reports_option_mismatches(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-06: single-select option drift reports issues.fields and exits 1."""
    # Arrange: remove options from Priority to trigger option drift detection.
    drifted_fields = load_json_fixture("project_fields.json")
    for field in drifted_fields["fields"]:
        if field["name"] == "Priority":
            field["options"] = [{"name": "High"}, {"name": "Medium"}]

    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner(fields_payload=drifted_fields))

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert set(payload["data"]["issues"].keys()) == {"fields"}
    assert any("Priority" in msg for msg in payload["data"]["issues"]["fields"])


@pytest.mark.regression
def test_cmd_config_skips_items_without_repository(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-25: draft/non-repo project items are skipped cleanly."""
    # Arrange: add a draft item lacking content.repository.
    items_with_draft = load_json_fixture("project_items.json")
    items_with_draft["items"].append({"content": {"title": "Draft item without repo"}})
    recorded: list[list[str]] = []

    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(
        "subprocess.run",
        make_gh_runner(items_payload=items_with_draft, recorded_cmds=recorded),
    )

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 0
    assert payload["data"] == {"ok": True, "issues": {}}
    checked_repos = sorted(
        {cmd[cmd.index("--repo") + 1] for cmd in recorded if cmd[:3] == ["gh", "label", "list"]}
    )
    assert checked_repos == ["glnnlhmn/crisp-ci", "glnnlhmn/p-mip"]


# ------------------------------------------------------------------------------
# GROUP 4: Error Handling, Rare Failures & CLI Guards
# Note: Required -p flag, missing blocked label, owner mismatch, missing gh,
# missing scopes/scope line, missing fields, non-zero/bad-JSON gh responses,
# ConfigError short-circuit, single/multi-section failures.
# ------------------------------------------------------------------------------


@pytest.mark.regression
def test_cmd_config_requires_project_number() -> None:
    """Verify TC-02: invoking mip config without -p/--project exits 2."""
    with pytest.raises(SystemExit) as exc_info:
        main(["config"])
    assert exc_info.value.code == 2


@pytest.mark.regression
def test_cmd_config_missing_blocked_label_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-07: a linked repo missing the blocked label fails with exit 1."""
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(
        "subprocess.run",
        make_gh_runner(
            labels_by_repo={
                "glnnlhmn/p-mip": ["blocked", "bug", "documentation", "enhancement"],
                "glnnlhmn/crisp-ci": ["bug", "documentation", "enhancement"],
            }
        ),
    )

    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert set(payload["data"]["issues"].keys()) == {"labels"}
    assert any("blocked" in msg for msg in payload["data"]["issues"]["labels"])


@pytest.mark.regression
def test_cmd_config_owner_type_mismatch_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    write_toml: Callable[[str, str], Path],
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-08: mismatched owner_type reports issues.owner and exits 1."""
    org_toml = write_toml(
        "config/org_p_mip.toml",
        '[owner]\nname = "glnnlhmn"\ntype = "org"\n',
    )
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner(owner_login_type="user"))

    exit_code = run_config(
        project_number=5,
        config_path=org_toml,
        schema_path=valid_schema_toml,
    )

    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert set(payload["data"]["issues"].keys()) == {"owner"}


@pytest.mark.regression
def test_cmd_config_missing_gh_binary_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
) -> None:
    """Verify TC-09: missing gh binary short-circuits with only issues.gh_cli."""
    monkeypatch.setattr("shutil.which", lambda _name: None)

    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert set(payload["data"]["issues"].keys()) == {"gh_cli"}


@pytest.mark.regression
def test_cmd_config_missing_project_scope_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-10: missing project/read:project scope reports issues.gh_auth."""
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner(auth_scopes="repo, gist"))

    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert set(payload["data"]["issues"].keys()) == {"gh_auth"}


@pytest.mark.regression
def test_cmd_config_missing_repo_scope_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-26: missing repo scope fails auth check and reports message."""
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner(auth_scopes="project"))

    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert set(payload["data"]["issues"].keys()) == {"gh_auth"}
    assert any("repo" in msg for msg in payload["data"]["issues"]["gh_auth"])


@pytest.mark.regression
def test_cmd_config_auth_output_without_scopes_line_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-27: gh auth status output lacking 'Token scopes:' fails cleanly."""
    runner = _make_failing_runner(
        make_gh_runner(),
        ("gh", "auth", "status"),
        returncode=0,
        stdout="Logged in to github.com as glnnlhmn\n",
        stderr="",
    )
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", runner)

    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert set(payload["data"]["issues"].keys()) == {"gh_auth"}


@pytest.mark.regression
def test_cmd_config_missing_fields_reported_stdout_exit_one(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-11: missing required project field reports issues.fields and exits 1."""
    incomplete_fields = load_json_fixture("project_fields.json")
    incomplete_fields["fields"] = [
        field for field in incomplete_fields["fields"] if field["name"] != "Sequence"
    ]

    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner(fields_payload=incomplete_fields))

    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert set(payload["data"]["issues"].keys()) == {"fields"}
    assert any("Sequence" in msg for msg in payload["data"]["issues"]["fields"])


@pytest.mark.regression
@pytest.mark.parametrize(
    ("match_prefix", "returncode", "stdout", "stderr", "section_key"),
    GH_SUBCOMMAND_ERROR_CASES,
)
def test_cmd_config_gh_subcommand_failures_handled(
    match_prefix: tuple[str, ...],
    returncode: int,
    stdout: str,
    stderr: str,
    section_key: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-13..TC-24: non-zero exits and invalid JSON populate issues[section]."""
    runner = _make_failing_runner(
        make_gh_runner(),
        match_prefix,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", runner)

    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert section_key in payload["data"]["issues"]
    if section_key == "gh_cli":
        assert set(payload["data"]["issues"].keys()) == {"gh_cli"}


@pytest.mark.regression
@pytest.mark.parametrize(
    ("prefix", "stdout", "section", "expected"),
    [
        pytest.param(("gh", "api"), "[]", "owner", "object", id="TC-35_owner_array"),
        pytest.param(("gh", "api"), "null", "owner", "object", id="TC-35_owner_null"),
        pytest.param(("gh", "project", "view"), "false", "project", "object", id="TC-35_project"),
        pytest.param(("gh", "project", "field-list"), "42", "fields", "object", id="TC-35_fields"),
        pytest.param(("gh", "project", "item-list"), '"x"', "repos", "object", id="TC-35_items"),
        pytest.param(("gh", "label", "list"), "{}", "labels", "array", id="TC-36_labels_object"),
        pytest.param(("gh", "label", "list"), "null", "labels", "array", id="TC-36_labels_null"),
    ],
)
def test_cmd_config_unexpected_json_root(
    prefix: tuple[str, ...],
    stdout: str,
    section: str,
    expected: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Report the invalid response shape instead of crashing or reporting schema drift."""
    runner = _make_failing_runner(make_gh_runner(), prefix, stdout=stdout, stderr="", returncode=0)
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", runner)

    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    data = _parse_stdout_json(capsys)["data"]
    assert exit_code == 1
    _assert_data_contract(data, expected_ok=False)
    assert set(data["issues"]) == {section}
    for message in data["issues"][section]:
        assert " ".join(prefix) in message
        assert f"expected a JSON {expected}" in message


@pytest.mark.regression
def test_cmd_config_missing_runtime_config_returns_exit_one(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    valid_schema_toml: Path,
) -> None:
    """Verify TC-28: ConfigError short-circuits with only issues.config and exits 1."""
    missing_cfg = tmp_path / "does_not_exist.toml"

    exit_code = run_config(
        project_number=5,
        config_path=missing_cfg,
        schema_path=valid_schema_toml,
    )

    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert set(payload["data"]["issues"].keys()) == {"config"}
    assert len(payload["data"]["issues"]["config"]) == 1


@pytest.mark.regression
def test_cmd_config_single_failure_omits_passing_sections(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-30: a single failing section emits only that section under issues."""
    # Arrange: fail only labels check; all other checks pass.
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(
        "subprocess.run",
        make_gh_runner(
            labels_by_repo={
                "glnnlhmn/p-mip": ["blocked", "bug", "documentation", "enhancement"],
                "glnnlhmn/crisp-ci": ["bug", "documentation", "enhancement"],
            }
        ),
    )

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert list(payload["data"]["issues"].keys()) == ["labels"]


@pytest.mark.regression
def test_cmd_config_multiple_failures_grouped_by_section(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    write_toml: Callable[[str, str], Path],
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-31: multiple failures group cleanly under only failing section keys."""
    # Arrange: fail gh_auth (missing repo), owner (type mismatch), and fields (missing Sequence).
    org_toml = write_toml(
        "config/org_multi.toml",
        '[owner]\nname = "glnnlhmn"\ntype = "org"\n',
    )
    incomplete_fields = load_json_fixture("project_fields.json")
    incomplete_fields["fields"] = [
        field for field in incomplete_fields["fields"] if field["name"] != "Sequence"
    ]
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(
        "subprocess.run",
        make_gh_runner(
            auth_scopes="project",
            owner_login_type="user",
            fields_payload=incomplete_fields,
        ),
    )

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=org_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    _assert_data_contract(payload["data"], expected_ok=False)
    assert set(payload["data"]["issues"].keys()) == {"gh_auth", "owner", "fields"}


# ------------------------------------------------------------------------------
# GROUP 6: Integrity & Invariants
# Note: Non-mutating read-only execution and output data schema parity.
# ------------------------------------------------------------------------------


@pytest.mark.integrity
def test_cmd_config_strictly_read_only(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-12: zero mutating gh subcommands are ever invoked."""
    recorded: list[list[str]] = []
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner(recorded_cmds=recorded))

    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )
    _parse_stdout_json(capsys)

    assert exit_code == 0
    assert len(recorded) > 0
    for cmd in recorded:
        assert not (MUTATING_GH_TOKENS & set(cmd)), f"Mutating gh command detected: {cmd}"


@pytest.mark.integrity
def test_cmd_config_output_data_schema_contract(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-32: all exit paths emit strictly {ok, issues} with valid section keys."""
    # 1. Clean pass
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner())
    code_ok = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )
    assert code_ok == 0
    _assert_data_contract(_parse_stdout_json(capsys)["data"], expected_ok=True)

    # 2. ConfigError short-circuit
    missing_cfg = tmp_path / "missing.toml"
    code_cfg = run_config(
        project_number=5,
        config_path=missing_cfg,
        schema_path=valid_schema_toml,
    )
    assert code_cfg == 1
    _assert_data_contract(_parse_stdout_json(capsys)["data"], expected_ok=False)

    # 3. gh_cli short-circuit
    monkeypatch.setattr("shutil.which", lambda _name: None)
    code_gh = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )
    assert code_gh == 1
    _assert_data_contract(_parse_stdout_json(capsys)["data"], expected_ok=False)


@pytest.mark.regression
def test_cmd_config_run_gh_uses_utf8_encoding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify _run_gh forces UTF-8 decoding with replacement for Windows safety."""
    captured_kwargs: dict[str, Any] = {}

    def _fake_subprocess_run(
        cmd: list[str],
        **kwargs: Any,
    ) -> subprocess.CompletedProcess[str]:
        captured_kwargs.update(kwargs)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr("subprocess.run", _fake_subprocess_run)

    res = _run_gh(["gh", "--version"])

    assert res.returncode == 0
    assert captured_kwargs["text"] is True
    assert captured_kwargs["encoding"] == "utf-8"
    assert captured_kwargs["errors"] == "replace"
