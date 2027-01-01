"""Path: src/p_mip/commands/config.py

Read-only environment, auth, owner, project schema, and label verification
for the ``mip config -p <NUM>`` command.

Operational Role:
 Executes strictly non-mutating ``gh`` CLI checks against the configured
 owner, target GitHub Projects v2 board, and linked repositories, compares
 live fields/options and required labels against ``config/p_mip.schema.toml``,
 and emits the standard JSON envelope to stdout with a minimal ``data``
 payload: ``{"ok": True, "issues": {}}`` on clean pass (exit 0) or
 ``{"ok": False, "issues": {<failing_section>: [<messages>]}}`` on failure
 (exit 1).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from p_mip.config import (
    DEFAULT_RUNTIME_CONFIG,
    DEFAULT_SCHEMA_CONFIG,
    ConfigError,
    OwnerConfig,
    ProjectSchema,
    load_runtime_config,
    load_schema,
)
from p_mip.output import emit_success

__version__ = "1.0.0+build.7"

__all__ = ["run_config"]

# ------------------------------------------------------------------------------
# Constants & Patterns
# ------------------------------------------------------------------------------

# Matches the "Token scopes: ..." line emitted by ``gh auth status``.
_SCOPE_LINE_RE = re.compile(r"Token scopes:\s*(.+)", re.IGNORECASE)
# Either scope grants read access to GitHub Projects v2 metadata.
_REQUIRED_PROJECT_SCOPES = frozenset({"project", "read:project"})


# ------------------------------------------------------------------------------
# Subprocess & Issue Recording Helpers
# ------------------------------------------------------------------------------


def _run_gh(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    """Execute a read-only ``gh`` command with ``shell=False``."""
    # Capture stdout/stderr as UTF-8 so non-ASCII payloads never fail on Windows.
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _parse_gh_json[T](stdout: str, command: str, expected: type[T]) -> T:
    """Decode a gh response and check its root before inspecting the contents."""
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON from {command}: {exc}") from exc

    if not isinstance(payload, expected):
        kind = "object" if expected is dict else "array"
        raise ValueError(f"Unexpected response from {command}: expected a JSON {kind}.")
    return payload


def _record_issues(
    issues: dict[str, list[str]],
    section: str,
    errs: list[str],
) -> None:
    """Attach a section key to ``issues`` only when it contains errors."""
    if errs:
        issues[section] = errs


# ------------------------------------------------------------------------------
# Preflight Checks (gh CLI & Auth Scopes)
# ------------------------------------------------------------------------------


def _check_gh_cli() -> list[str]:
    """Verify the ``gh`` binary exists on PATH and responds to ``--version``."""
    gh_path = shutil.which("gh")
    # Short-circuit when gh is missing so later subprocess calls are never attempted.
    if gh_path is None:
        return ["gh CLI binary not found on PATH."]

    res = _run_gh(["gh", "--version"])
    # Preserve stderr detail when available; fall back to a generic diagnostic.
    if res.returncode != 0:
        detail = res.stderr.strip() or "gh --version exited non-zero."
        return [detail]
    return []


def _parse_scopes(stdout: str) -> list[str]:
    """Extract normalized token scope names from ``gh auth status`` output."""
    match = _SCOPE_LINE_RE.search(stdout)
    # Missing scope lines indicate unparsed or restricted auth status output.
    if match is None:
        return []
    raw_items = match.group(1).split(",")
    # Strip surrounding quotes emitted by gh on Windows and POSIX terminals.
    return [item.strip().strip("'\"") for item in raw_items if item.strip()]


def _check_gh_auth() -> list[str]:
    """Verify active ``gh`` authentication and required read scopes."""
    res = _run_gh(["gh", "auth", "status"])
    # Abort early if the user is logged out or token validation fails.
    if res.returncode != 0:
        detail = res.stderr.strip() or "gh auth status failed."
        return [detail]

    # gh writes auth status to stdout or stderr depending on CLI version.
    combined = f"{res.stdout}\n{res.stderr}"
    scope_set = set(_parse_scopes(combined))

    errors: list[str] = []
    # Require at least one Projects v2 read scope.
    if not (_REQUIRED_PROJECT_SCOPES & scope_set):
        errors.append("Missing required gh auth scope: project or read:project.")
    # Repository scope is needed to inspect labels on linked repositories.
    if "repo" not in scope_set:
        errors.append("Missing required gh auth scope: repo.")
    return errors


# ------------------------------------------------------------------------------
# Owner & Project Checks
# ------------------------------------------------------------------------------


def _check_owner(owner: OwnerConfig) -> list[str]:
    """Verify configured owner login and type (``user`` vs ``org``) match GitHub."""
    res = _run_gh(["gh", "api", f"users/{owner.name}"])
    # Fail fast when the owner cannot be resolved via the GitHub REST API.
    if res.returncode != 0:
        detail = res.stderr.strip() or f"Failed to look up owner '{owner.name}'."
        return [detail]

    # Guard against truncated or non-JSON responses from gh api.
    try:
        payload = _parse_gh_json(res.stdout, f"gh api users/{owner.name}", dict)
    except ValueError as exc:
        return [str(exc)]

    # Normalize GitHub's "Organization" string to match config schema's "org".
    api_type = str(payload.get("type", "")).lower()
    actual_type = "org" if api_type == "organization" else api_type
    if actual_type != owner.type:
        return [
            (
                f"Owner type mismatch for '{owner.name}': "
                f"configured '{owner.type}', GitHub reports '{actual_type}'."
            )
        ]
    return []


def _check_project(
    owner: OwnerConfig,
    project_number: int,
) -> list[str]:
    """Verify the target GitHub Projects v2 board exists and is readable."""
    # Query project metadata strictly in read-only JSON mode.
    res = _run_gh(
        [
            "gh",
            "project",
            "view",
            str(project_number),
            "--owner",
            owner.name,
            "--format",
            "json",
        ]
    )
    # Surface permission or missing-project errors without throwing.
    if res.returncode != 0:
        detail = res.stderr.strip() or f"Project #{project_number} not accessible."
        return [detail]

    # Guard against malformed JSON from gh project view.
    try:
        _parse_gh_json(res.stdout, "gh project view", dict)
    except ValueError as exc:
        return [str(exc)]
    return []


# ------------------------------------------------------------------------------
# Project Field & Single-Select Option Drift Checks
# ------------------------------------------------------------------------------


def _has_option_drift(
    expected_options: tuple[str, ...],
    live_field: dict[str, Any],
) -> bool:
    """Return True when a ``single_select`` field's options diverge from schema."""
    # Coerce missing/null options lists to empty so iteration is always safe.
    raw_options = live_field.get("options") or []
    live_names = [str(opt.get("name", "")) for opt in raw_options if isinstance(opt, dict)]
    missing = [opt for opt in expected_options if opt not in live_names]
    extra = [opt for opt in live_names if opt not in expected_options]
    return bool(missing or extra)


def _evaluate_field_drift(
    live_map: dict[str, dict[str, Any]],
    schema: ProjectSchema,
) -> list[str]:
    """Diff live project fields and options against the expected schema.

    Extra live fields not declared in the schema are informational only and
    never trigger a failure.
    """
    missing: list[str] = []
    option_mismatches: list[str] = []

    for name, field_schema in schema.fields.items():
        if name not in live_map:
            missing.append(name)
            continue
        if field_schema.type == "single_select" and _has_option_drift(
            field_schema.options, live_map[name]
        ):
            option_mismatches.append(name)

    errors: list[str] = []
    if missing:
        errors.append(f"Missing project fields: {', '.join(sorted(missing))}.")
    if option_mismatches:
        names = ", ".join(sorted(option_mismatches))
        errors.append(f"Single-select option mismatches on: {names}.")
    return errors


def _check_fields(
    owner: OwnerConfig,
    project_number: int,
    schema: ProjectSchema,
) -> list[str]:
    """Compare live project fields and single-select options against the schema."""
    res = _run_gh(
        [
            "gh",
            "project",
            "field-list",
            str(project_number),
            "--owner",
            owner.name,
            "--format",
            "json",
        ]
    )
    if res.returncode != 0:
        detail = res.stderr.strip() or "gh project field-list failed."
        return [detail]

    try:
        payload = _parse_gh_json(res.stdout, "gh project field-list", dict)
    except ValueError as exc:
        return [str(exc)]

    # Index valid field dictionaries by name for O(1) schema comparison.
    live_map = {
        str(field["name"]): field
        for field in payload.get("fields", [])
        if isinstance(field, dict) and "name" in field
    }
    return _evaluate_field_drift(live_map, schema)


# ------------------------------------------------------------------------------
# Linked Repository Discovery & Label Verification
# ------------------------------------------------------------------------------


def _get_linked_repos(
    owner: OwnerConfig,
    project_number: int,
) -> tuple[list[str], list[str]]:
    """Discover unique repositories linked to items in the target project."""
    res = _run_gh(
        [
            "gh",
            "project",
            "item-list",
            str(project_number),
            "--owner",
            owner.name,
            "--format",
            "json",
        ]
    )
    if res.returncode != 0:
        detail = res.stderr.strip() or "gh project item-list failed."
        return ([], [detail])

    try:
        payload = _parse_gh_json(res.stdout, "gh project item-list", dict)
    except ValueError as exc:
        return ([], [str(exc)])

    repos: set[str] = set()
    # Skip draft or non-issue items that lack a content.repository field.
    for item in payload.get("items", []):
        content = item.get("content") if isinstance(item, dict) else None
        repo = content.get("repository") if isinstance(content, dict) else None
        if isinstance(repo, str) and repo.strip():
            repos.add(repo.strip())

    return (sorted(repos), [])


def _check_single_repo_labels(
    repo: str,
    required_labels: list[str],
) -> list[str]:
    """Check required labels for a single GitHub repository."""
    res = _run_gh(["gh", "label", "list", "--repo", repo, "--json", "name"])
    if res.returncode != 0:
        detail = res.stderr.strip() or f"gh label list failed for {repo}."
        return [detail]

    try:
        payload = _parse_gh_json(res.stdout, f"gh label list ({repo})", list)
    except ValueError as exc:
        return [str(exc)]

    present = {
        str(entry["name"]) for entry in payload if isinstance(entry, dict) and "name" in entry
    }
    missing = [label for label in required_labels if label not in present]
    if missing:
        return [f"Repo '{repo}' missing required labels: {', '.join(missing)}."]
    return []


def _check_labels(
    repos: list[str],
    schema: ProjectSchema,
) -> list[str]:
    """Verify required labels (including ``blocked``) exist in every linked repo."""
    required_labels = sorted(
        name for name, label_cfg in schema.labels.items() if label_cfg.required
    )
    errors: list[str] = []
    # Check each linked repository independently so all gaps are reported at once.
    for repo in repos:
        errors.extend(_check_single_repo_labels(repo, required_labels))
    return errors


# ------------------------------------------------------------------------------
# Public Command Entrypoint
# ------------------------------------------------------------------------------


def run_config(
    *,
    project_number: int,
    config_path: Path = DEFAULT_RUNTIME_CONFIG,
    schema_path: Path = DEFAULT_SCHEMA_CONFIG,
) -> int:
    """Run read-only verification checks and emit the JSON report to stdout.

    Returns ``0`` when all required checks pass, or ``1`` when any check fails.
    """
    owner_name = ""
    owner_type = "user"
    issues: dict[str, list[str]] = {}

    # Load runtime owner config and static schema before issuing any gh call.
    try:
        owner = load_runtime_config(config_path)
        owner_name = owner.name
        owner_type = owner.type
        schema = load_schema(schema_path)
    except ConfigError as exc:
        emit_success(
            command="config",
            owner=owner_name,
            owner_type=owner_type,
            args={"project": project_number},
            data={"ok": False, "issues": {"config": [str(exc)]}},
        )
        return 1

    # --- Preflight Checks (gh CLI & Auth) ---
    _record_issues(issues, "gh_cli", _check_gh_cli())
    if "gh_cli" in issues:
        emit_success(
            command="config",
            owner=owner_name,
            owner_type=owner_type,
            args={"project": project_number},
            data={"ok": False, "issues": issues},
        )
        return 1

    _record_issues(issues, "gh_auth", _check_gh_auth())

    # --- Owner, Project, Field Schema & Linked Repo Label Checks ---
    _record_issues(issues, "owner", _check_owner(owner))
    _record_issues(issues, "project", _check_project(owner, project_number))
    _record_issues(issues, "fields", _check_fields(owner, project_number, schema))

    linked_repos, repo_errs = _get_linked_repos(owner, project_number)
    _record_issues(issues, "repos", repo_errs)
    _record_issues(issues, "labels", _check_labels(linked_repos, schema))

    overall_ok = not issues
    emit_success(
        command="config",
        owner=owner_name,
        owner_type=owner_type,
        args={"project": project_number},
        data={"ok": overall_ok, "issues": issues},
    )
    return 0 if overall_ok else 1
