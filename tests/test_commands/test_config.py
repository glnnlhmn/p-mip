"""Path: tests/test_commands/test_config.py

Offline unit, regression, integration, and integrity tests for
``p_mip.commands.config`` (TC-01..TC-28).

Operational Role:
 Verifies the read-only ``mip config -p <NUM>`` diagnostic command using
 shared ``make_gh_runner`` and ``MUTATING_GH_TOKENS`` from ``tests/conftest.py``
 backed by JSON fixtures in ``tests/fixtures/``. Enforces required
 ``-p/--project`` CLI validation, ``gh`` binary/auth/scope checks, owner/type
 verification, project field & single-select option parity, linked-repository
 ``blocked`` label checks, defensive non-zero/malformed-JSON/ConfigError
 paths, JSON stdout reporting on both pass (exit 0) and check-failure
 (exit 1), and zero mutating ``gh`` calls for 100% statement/branch coverage.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from p_mip.cli import main
from p_mip.commands.config import run_config
from tests.conftest import MUTATING_GH_TOKENS, load_json_fixture

__version__ = "1.0.0+build.6"

# ------------------------------------------------------------------------------
# Local Test Helpers
# ------------------------------------------------------------------------------


def _parse_stdout_json(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    """Parse the single JSON envelope emitted to stdout."""
    # Ensure the command always emits structured JSON rather than silent output.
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


# ------------------------------------------------------------------------------
# Module-Level Parameter Sets (1:1 Mapped to cmd_config Tab: TC-13..TC-24)
# ------------------------------------------------------------------------------

# Covers non-zero exit codes and malformed JSON for every gh subcommand.
GH_SUBCOMMAND_ERROR_CASES = [
    # gh --version returning non-zero
    pytest.param(
        ("gh", "--version"),
        1,
        "",
        "version error",
        "gh_cli",
        id="TC-13_gh_version_nonzero",
    ),
    # gh auth status returning non-zero (logged out)
    pytest.param(
        ("gh", "auth", "status"),
        1,
        "",
        "not logged in",
        "gh_auth",
        id="TC-14_gh_auth_status_nonzero",
    ),
    # gh api users/<owner> returning non-zero
    pytest.param(
        ("gh", "api"),
        1,
        "",
        "owner lookup failed",
        "owner",
        id="TC-15_gh_api_owner_nonzero",
    ),
    # gh api users/<owner> returning invalid JSON
    pytest.param(
        ("gh", "api"),
        0,
        "{not-json",
        "",
        "owner",
        id="TC-16_gh_api_owner_bad_json",
    ),
    # gh project view returning non-zero
    pytest.param(
        ("gh", "project", "view"),
        1,
        "",
        "project not found",
        "project",
        id="TC-17_gh_project_view_nonzero",
    ),
    # gh project view returning invalid JSON
    pytest.param(
        ("gh", "project", "view"),
        0,
        "{not-json",
        "",
        "project",
        id="TC-18_gh_project_view_bad_json",
    ),
    # gh project field-list returning non-zero
    pytest.param(
        ("gh", "project", "field-list"),
        1,
        "",
        "field-list failed",
        "fields",
        id="TC-19_gh_field_list_nonzero",
    ),
    # gh project field-list returning invalid JSON
    pytest.param(
        ("gh", "project", "field-list"),
        0,
        "{not-json",
        "",
        "fields",
        id="TC-20_gh_field_list_bad_json",
    ),
    # gh project item-list returning non-zero
    pytest.param(
        ("gh", "project", "item-list"),
        1,
        "",
        "item-list failed",
        "repos",
        id="TC-21_gh_item_list_nonzero",
    ),
    # gh project item-list returning invalid JSON
    pytest.param(
        ("gh", "project", "item-list"),
        0,
        "{not-json",
        "",
        "repos",
        id="TC-22_gh_item_list_bad_json",
    ),
    # gh label list returning non-zero
    pytest.param(
        ("gh", "label", "list"),
        1,
        "",
        "label list failed",
        "labels",
        id="TC-23_gh_label_list_nonzero",
    ),
    # gh label list returning invalid JSON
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
    """Verify TC-01: all read-only checks pass and emit ok=True with exit 0."""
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
    assert data["ok"] is True
    assert data["checks"]["gh_cli"]["ok"] is True
    assert data["checks"]["gh_auth"]["ok"] is True
    assert data["checks"]["owner"]["ok"] is True
    assert data["checks"]["project"]["ok"] is True
    assert data["checks"]["fields"]["ok"] is True
    assert data["checks"]["labels"]["ok"] is True
    assert data["errors"] == []


# ------------------------------------------------------------------------------
# GROUP 2: Core Logic & Happy Paths
# Note: Linked-repository blocked labels and extra non-schema fields.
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
    labels_check = payload["data"]["checks"]["labels"]
    assert exit_code == 0
    assert labels_check["ok"] is True
    assert set(labels_check["by_repo"].keys()) == {
        "glnnlhmn/p-mip",
        "glnnlhmn/crisp-ci",
    }


@pytest.mark.unit
def test_cmd_config_extra_fields_do_not_fail(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-04: extra live project fields are reported without failing."""
    # Arrange: append an extra field not declared in p_mip.schema.toml.
    fields_with_extra = load_json_fixture("project_fields.json")
    fields_with_extra["fields"].append({"name": "Custom Note", "dataType": "TEXT"})

    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(
        "subprocess.run", make_gh_runner(fields_payload=fields_with_extra)
    )

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    fields_check = payload["data"]["checks"]["fields"]
    assert exit_code == 0
    assert payload["data"]["ok"] is True
    assert fields_check["ok"] is True
    assert "Custom Note" in fields_check["extra"]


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
    assert payload["data"]["checks"]["gh_auth"]["ok"] is True


@pytest.mark.regression
def test_cmd_config_reports_option_mismatches(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-06: single-select option drift emits stdout JSON and exits 1."""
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
    assert payload["data"]["ok"] is False
    assert payload["data"]["checks"]["fields"]["ok"] is False
    assert "Priority" in payload["data"]["checks"]["fields"]["option_mismatches"]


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

    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(
        "subprocess.run", make_gh_runner(items_payload=items_with_draft)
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
    assert payload["data"]["checks"]["repos"]["ok"] is True
    assert payload["data"]["checks"]["repos"]["linked"] == [
        "glnnlhmn/crisp-ci",
        "glnnlhmn/p-mip",
    ]


# ------------------------------------------------------------------------------
# GROUP 4: Error Handling, Rare Failures & CLI Guards
# Note: Required -p flag, missing blocked label, owner mismatch, missing gh,
# missing scopes/scope line, missing fields, non-zero/bad-JSON gh responses,
# and ConfigError handling.
# ------------------------------------------------------------------------------


@pytest.mark.regression
def test_cmd_config_requires_project_number() -> None:
    """Verify TC-02: invoking mip config without -p/--project exits 2."""
    # Act / Assert: argparse enforces required -p/--project.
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
    # Arrange: omit 'blocked' from crisp-ci while keeping it in p-mip.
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
    assert payload["data"]["ok"] is False
    assert payload["data"]["checks"]["labels"]["ok"] is False


@pytest.mark.regression
def test_cmd_config_owner_type_mismatch_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    write_toml: Callable[[str, str], Path],
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-08: mismatched owner_type fails checks.owner and exits 1."""
    # Arrange: configure owner as 'org' while mock GitHub reports 'user'.
    org_toml = write_toml(
        "config/org_p_mip.toml",
        '[owner]\nname = "glnnlhmn"\ntype = "org"\n',
    )
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(
        "subprocess.run",
        make_gh_runner(owner_login_type="user"),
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
    assert payload["data"]["ok"] is False
    assert payload["data"]["checks"]["owner"]["ok"] is False


@pytest.mark.regression
def test_cmd_config_missing_gh_binary_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
) -> None:
    """Verify TC-09: missing gh binary reports checks.gh_cli.ok=False and exits 1."""
    # Arrange: simulate gh absent from PATH.
    monkeypatch.setattr("shutil.which", lambda _name: None)

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    assert payload["data"]["ok"] is False
    assert payload["data"]["checks"]["gh_cli"]["ok"] is False


@pytest.mark.regression
def test_cmd_config_missing_project_scope_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-10: missing project/read:project scope fails auth check and exits 1."""
    # Arrange: token includes repo/gist but lacks project and read:project.
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner(auth_scopes="repo, gist"))

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    assert payload["data"]["ok"] is False
    assert payload["data"]["checks"]["gh_auth"]["ok"] is False


@pytest.mark.regression
def test_cmd_config_missing_repo_scope_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-26: missing repo scope fails auth check and exits 1."""
    # Arrange: token includes project but omits repo.
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner(auth_scopes="project"))

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    assert payload["data"]["checks"]["gh_auth"]["ok"] is False
    assert any("repo" in msg for msg in payload["data"]["errors"])


@pytest.mark.regression
def test_cmd_config_auth_output_without_scopes_line_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-27: gh auth status output lacking 'Token scopes:' fails cleanly."""
    # Arrange: return exit 0 from gh auth status without a Token scopes line.
    runner = _make_failing_runner(
        make_gh_runner(),
        ("gh", "auth", "status"),
        returncode=0,
        stdout="Logged in to github.com as glnnlhmn\n",
        stderr="",
    )
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", runner)

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    assert payload["data"]["checks"]["gh_auth"]["ok"] is False
    assert payload["data"]["checks"]["gh_auth"]["scopes"] == []


@pytest.mark.regression
def test_cmd_config_missing_fields_reported_stdout_exit_one(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-11: missing required project field is reported on stdout with exit 1."""
    # Arrange: remove the required Sequence field from the fixture payload.
    incomplete_fields = load_json_fixture("project_fields.json")
    incomplete_fields["fields"] = [
        field for field in incomplete_fields["fields"] if field["name"] != "Sequence"
    ]

    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(
        "subprocess.run", make_gh_runner(fields_payload=incomplete_fields)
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
    assert payload["data"]["ok"] is False
    assert "Sequence" in payload["data"]["checks"]["fields"]["missing"]


@pytest.mark.regression
@pytest.mark.parametrize(
    ("match_prefix", "returncode", "stdout", "stderr", "check_key"),
    GH_SUBCOMMAND_ERROR_CASES,
)
def test_cmd_config_gh_subcommand_failures_handled(
    match_prefix: tuple[str, ...],
    returncode: int,
    stdout: str,
    stderr: str,
    check_key: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    valid_owner_toml: Path,
    valid_schema_toml: Path,
    make_gh_runner: Callable[..., Any],
) -> None:
    """Verify TC-13..TC-24: non-zero exits and invalid JSON from gh are reported safely."""
    # Arrange: wrap the default runner to fail only the target gh subcommand.
    runner = _make_failing_runner(
        make_gh_runner(),
        match_prefix,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", runner)

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    assert payload["data"]["ok"] is False
    assert payload["data"]["checks"][check_key]["ok"] is False


@pytest.mark.regression
def test_cmd_config_missing_runtime_config_returns_exit_one(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    valid_schema_toml: Path,
) -> None:
    """Verify TC-28: ConfigError during runtime/schema load emits JSON and exits 1."""
    # Arrange: point at a nonexistent runtime config path.
    missing_cfg = tmp_path / "does_not_exist.toml"

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=missing_cfg,
        schema_path=valid_schema_toml,
    )

    # Assert
    payload = _parse_stdout_json(capsys)
    assert exit_code == 1
    assert payload["data"]["ok"] is False
    assert len(payload["data"]["errors"]) == 1


# ------------------------------------------------------------------------------
# GROUP 6: Integrity & Invariants
# Note: Non-mutating read-only execution guarantee.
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
    # Arrange: capture every gh invocation made during run_config.
    recorded: list[list[str]] = []
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr("subprocess.run", make_gh_runner(recorded_cmds=recorded))

    # Act
    exit_code = run_config(
        project_number=5,
        config_path=valid_owner_toml,
        schema_path=valid_schema_toml,
    )
    _parse_stdout_json(capsys)

    # Assert: none of the captured commands contain mutating gh verbs.
    assert exit_code == 0
    assert len(recorded) > 0
    for cmd in recorded:
        assert not (MUTATING_GH_TOKENS & set(cmd)), (
            f"Mutating gh command detected: {cmd}"
        )
