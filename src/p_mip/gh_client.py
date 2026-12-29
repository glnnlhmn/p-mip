"""Path: src/p_mip/gh_client.py

Cross-platform subprocess wrapper for the GitHub CLI (`gh`).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

from p_mip.errors import GhApiError, GhAuthError, GhInvalidJsonError, GhNotFoundError


def find_gh() -> str:
    """Verify `gh` is available on PATH and return its resolved executable path."""
    path = shutil.which("gh")
    if not path:
        raise GhNotFoundError(
            "GitHub CLI ('gh') was not found on PATH.",
            details={"binary": "gh"},
        )
    return path


def run_gh(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Execute `gh` using an argument list (shell=False) with UTF-8 decoding."""
    gh_bin = find_gh()
    cmd = [gh_bin, *args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError as exc:
        raise GhNotFoundError(
            "GitHub CLI ('gh') could not be executed.",
            details={"binary": gh_bin},
        ) from exc

    if check and proc.returncode != 0:
        stderr = (proc.stderr or "").strip()
        lower = stderr.lower()
        if (
            "not logged in" in lower
            or "auth login" in lower
            or "http 401" in lower
            or "http 403" in lower
        ):
            raise GhAuthError(
                "GitHub CLI authentication or scope check failed.",
                details={"returncode": proc.returncode, "gh_stderr": stderr},
            )
        raise GhApiError(
            f"gh command failed with exit code {proc.returncode}.",
            details={"args": args, "returncode": proc.returncode, "gh_stderr": stderr},
        )
    return proc


def run_gh_json(args: list[str]) -> Any:
    """Run `gh` and parse stdout directly as JSON."""
    proc = run_gh(args, check=True)
    try:
        return json.loads(proc.stdout)
    except (json.JSONDecodeError, TypeError) as exc:
        raise GhInvalidJsonError(
            "Failed to parse JSON output from gh.",
            details={"args": args, "error": str(exc)},
        ) from exc


def check_auth_status() -> dict[str, Any]:
    """Run `gh auth status` and return status details."""
    proc = run_gh(["auth", "status"], check=False)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": (proc.stdout or "").strip(),
        "stderr": (proc.stderr or "").strip(),
    }
