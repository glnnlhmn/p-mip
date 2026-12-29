"""Path: tests/test_gh_client.py

Unit and regression tests for `p_mip.gh_client` (Issues #20 and #27).
"""

from __future__ import annotations

import subprocess
from unittest.mock import patch

import pytest

from p_mip.errors import GhApiError, GhAuthError, GhInvalidJsonError, GhNotFoundError
from p_mip.gh_client import check_auth_status, find_gh, run_gh, run_gh_json


def _make_proc(
    args: list[str],
    *,
    returncode: int = 0,
    stdout: str | None = "",
    stderr: str | None = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=args,
        returncode=returncode,
        stdout=stdout,  # type: ignore[arg-type]
        stderr=stderr,  # type: ignore[arg-type]
    )


# ------------------------------------------------------------------------------
# Normal Tests
# ------------------------------------------------------------------------------


@pytest.mark.unit
def test_check_gh_binary_found() -> None:
    """TC-01: find_gh returns the resolved path when gh is on PATH."""
    with patch("p_mip.gh_client.shutil.which", return_value="/usr/bin/gh"):
        assert find_gh() == "/usr/bin/gh"


@pytest.mark.unit
def test_run_gh_uses_arg_list_shell_false() -> None:
    """TC-02: run_gh invokes subprocess.run with list args, shell=False, and UTF-8."""
    expected = _make_proc(["/usr/bin/gh", "--version"], stdout="gh version 2.0.0\n")
    with (
        patch("p_mip.gh_client.find_gh", return_value="/usr/bin/gh"),
        patch("p_mip.gh_client.subprocess.run", return_value=expected) as mock_run,
    ):
        result = run_gh(["--version"])

    assert result is expected
    mock_run.assert_called_once_with(
        ["/usr/bin/gh", "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


@pytest.mark.unit
def test_run_gh_json_parses_valid_ascii_json() -> None:
    """TC-08: run_gh_json parses valid ASCII JSON stdout."""
    proc = _make_proc(["gh", "issue", "list"], stdout='{"items": [1, 2, 3]}')
    with patch("p_mip.gh_client.run_gh", return_value=proc):
        assert run_gh_json(["issue", "list"]) == {"items": [1, 2, 3]}


@pytest.mark.unit
def test_check_auth_status_ok_strips_output() -> None:
    """TC-09: check_auth_status returns ok=True and stripped streams on exit 0."""
    proc = _make_proc(
        ["gh", "auth", "status"],
        returncode=0,
        stdout="  Logged in  \n",
        stderr="  scopes: repo  \n",
    )
    with patch("p_mip.gh_client.run_gh", return_value=proc):
        assert check_auth_status() == {
            "ok": True,
            "returncode": 0,
            "stdout": "Logged in",
            "stderr": "scopes: repo",
        }


# ------------------------------------------------------------------------------
# Edge Tests
# ------------------------------------------------------------------------------


@pytest.mark.unit
def test_run_gh_check_false_returns_nonzero_proc() -> None:
    """TC-10: run_gh(..., check=False) returns CompletedProcess on non-zero exit."""
    proc = _make_proc(["gh", "auth", "status"], returncode=1, stderr="not logged in")
    with (
        patch("p_mip.gh_client.find_gh", return_value="/usr/bin/gh"),
        patch("p_mip.gh_client.subprocess.run", return_value=proc),
    ):
        result = run_gh(["auth", "status"], check=False)

    assert result.returncode == 1


@pytest.mark.unit
def test_run_gh_json_decodes_utf8_under_cp1252() -> None:
    """TC-11 (Issue #20): non-ASCII UTF-8 characters decode cleanly with errors='replace'."""
    payload = '{"title": "Sprint 2 \u2014 \u201cUTF-8\u201d caf\u00e9"}'
    proc = _make_proc(["gh", "project", "item-list"], stdout=payload)
    with (
        patch("p_mip.gh_client.find_gh", return_value="/usr/bin/gh"),
        patch("p_mip.gh_client.subprocess.run", return_value=proc) as mock_run,
    ):
        data = run_gh_json(["project", "item-list"])

    assert data == {"title": "Sprint 2 \u2014 \u201cUTF-8\u201d caf\u00e9"}
    _, kwargs = mock_run.call_args
    assert kwargs["encoding"] == "utf-8"
    assert kwargs["errors"] == "replace"


@pytest.mark.unit
def test_check_auth_status_nonzero_returns_not_ok() -> None:
    """TC-12: check_auth_status returns ok=False and stripped streams on non-zero exit."""
    proc = _make_proc(
        ["gh", "auth", "status"],
        returncode=1,
        stdout="  \n",
        stderr="  You are not logged into any GitHub hosts.  \n",
    )
    with patch("p_mip.gh_client.run_gh", return_value=proc):
        assert check_auth_status() == {
            "ok": False,
            "returncode": 1,
            "stdout": "",
            "stderr": "You are not logged into any GitHub hosts.",
        }


# ------------------------------------------------------------------------------
# Rare Tests
# ------------------------------------------------------------------------------


@pytest.mark.unit
def test_run_gh_timeout_or_os_error() -> None:
    """TC-03: OSError from subprocess.run propagates cleanly if not FileNotFoundError."""
    with (
        patch("p_mip.gh_client.find_gh", return_value="/usr/bin/gh"),
        patch(
            "p_mip.gh_client.subprocess.run", side_effect=OSError("permission denied")
        ),
        pytest.raises(OSError, match="permission denied"),
    ):
        run_gh(["--version"])


@pytest.mark.unit
def test_run_gh_file_not_found_raises_not_found() -> None:
    """TC-13: FileNotFoundError from subprocess.run maps to GhNotFoundError."""
    with (
        patch("p_mip.gh_client.find_gh", return_value="/usr/bin/gh"),
        patch("p_mip.gh_client.subprocess.run", side_effect=FileNotFoundError("gone")),
        pytest.raises(GhNotFoundError) as exc_info,
    ):
        run_gh(["--version"])

    assert exc_info.value.details == {"binary": "/usr/bin/gh"}


@pytest.mark.unit
def test_run_gh_none_stderr_handled_cleanly() -> None:
    """TC-14: proc.stderr=None on non-zero exit raises GhApiError without AttributeError."""
    proc = _make_proc(["gh", "api", "user"], returncode=2, stderr=None)
    with (
        patch("p_mip.gh_client.find_gh", return_value="/usr/bin/gh"),
        patch("p_mip.gh_client.subprocess.run", return_value=proc),
        pytest.raises(GhApiError) as exc_info,
    ):
        run_gh(["api", "user"])

    assert exc_info.value.details["gh_stderr"] == ""


@pytest.mark.unit
def test_run_gh_json_none_stdout_handled() -> None:
    """TC-15: proc.stdout=None in run_gh_json raises GhInvalidJsonError."""
    proc = _make_proc(["gh", "issue", "list"], stdout=None)
    with (
        patch("p_mip.gh_client.run_gh", return_value=proc),
        pytest.raises(GhInvalidJsonError),
    ):
        run_gh_json(["issue", "list"])


@pytest.mark.unit
def test_check_auth_status_none_streams_handled() -> None:
    """TC-16: stdout=None and stderr=None in check_auth_status become empty strings."""
    proc = _make_proc(["gh", "auth", "status"], returncode=0, stdout=None, stderr=None)
    with patch("p_mip.gh_client.run_gh", return_value=proc):
        assert check_auth_status() == {
            "ok": True,
            "returncode": 0,
            "stdout": "",
            "stderr": "",
        }


# ------------------------------------------------------------------------------
# Guard Tests
# ------------------------------------------------------------------------------


@pytest.mark.unit
def test_missing_gh_binary_raises_not_found() -> None:
    """TC-04: find_gh raises GhNotFoundError when shutil.which returns None."""
    with (
        patch("p_mip.gh_client.shutil.which", return_value=None),
        pytest.raises(GhNotFoundError) as exc_info,
    ):
        find_gh()

    assert exc_info.value.details == {"binary": "gh"}


@pytest.mark.unit
def test_unauthenticated_raises_auth_error() -> None:
    """TC-05: non-zero exit with 'not logged in' raises GhAuthError."""
    proc = _make_proc(
        ["gh", "auth", "status"], returncode=1, stderr="You are not logged in."
    )
    with (
        patch("p_mip.gh_client.find_gh", return_value="/usr/bin/gh"),
        patch("p_mip.gh_client.subprocess.run", return_value=proc),
        pytest.raises(GhAuthError),
    ):
        run_gh(["auth", "status"])


@pytest.mark.unit
def test_malformed_gh_json_raises_invalid_json() -> None:
    """TC-06: malformed JSON stdout raises GhInvalidJsonError."""
    proc = _make_proc(["gh", "issue", "list"], stdout="{broken")
    with (
        patch("p_mip.gh_client.run_gh", return_value=proc),
        pytest.raises(GhInvalidJsonError),
    ):
        run_gh_json(["issue", "list"])


@pytest.mark.unit
def test_nonzero_exit_captures_gh_stderr() -> None:
    """TC-07: non-auth non-zero exit raises GhApiError containing gh_stderr."""
    proc = _make_proc(["gh", "project", "view"], returncode=1, stderr="  boom  \n")
    with (
        patch("p_mip.gh_client.find_gh", return_value="/usr/bin/gh"),
        patch("p_mip.gh_client.subprocess.run", return_value=proc),
        pytest.raises(GhApiError) as exc_info,
    ):
        run_gh(["project", "view"])

    assert exc_info.value.details["returncode"] == 1
    assert exc_info.value.details["gh_stderr"] == "boom"


@pytest.mark.unit
@pytest.mark.parametrize(
    "stderr_msg",
    [
        "NOT LOGGED IN to GitHub",
        "Run gh AUTH LOGIN to authenticate",
        "HTTP 401: Bad credentials",
        "HTTP 403: Resource not accessible by integration",
    ],
)
def test_run_gh_auth_phrases_case_insensitive(stderr_msg: str) -> None:
    """TC-17: auth error phrases match case-insensitively and raise GhAuthError."""
    proc = _make_proc(["gh", "api", "graphql"], returncode=1, stderr=stderr_msg)
    with (
        patch("p_mip.gh_client.find_gh", return_value="/usr/bin/gh"),
        patch("p_mip.gh_client.subprocess.run", return_value=proc),
        pytest.raises(GhAuthError),
    ):
        run_gh(["api", "graphql"])
