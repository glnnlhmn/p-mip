"""Path: src/p_mip/commands/config.py

Read-only environment, auth, owner, project schema, and label verification
for the ``mip config -p <NUM>`` command.

Operational Role:
 Executes strictly non-mutating ``gh`` CLI checks against the configured
 owner, target GitHub Projects v2 board, and linked repositories, compares
 live fields/options and required labels against ``config/p_mip.schema.toml``,
 and emits the standard JSON envelope to stdout (exit 0 when ``data.ok`` is
 True, exit 1 when any check fails).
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

__version__ = "1.0.0+build.5"

__all__ = ["run_config"]

# ------------------------------------------------------------------------------
# Constants & Patterns
# ------------------------------------------------------------------------------

# Matches the "Token scopes: ..." line emitted by ``gh auth status``.
_SCOPE_LINE_RE = re.compile(r"Token scopes:\s*(.+)", re.IGNORECASE)
# Either scope grants read access to GitHub Projects v2 metadata.
_REQUIRED_PROJECT_SCOPES = frozenset({"project", "read:project"})


# ------------------------------------------------------------------------------
# Subprocess Execution Helper
# ------------------------------------------------------------------------------


def _run_gh(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    """Execute a read-only ``gh`` command with ``shell=False``."""
    # Capture stdout/stderr as text so callers can inspect errors without raising.
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


# ------------------------------------------------------------------------------
# Preflight Checks (gh CLI & Auth Scopes)
# ------------------------------------------------------------------------------


def _check_gh_cli() -> tuple[dict[str, Any], list[str]]:
    """Verify the ``gh`` binary exists on PATH and responds to ``--version``."""
    gh_path = shutil.which("gh")
    # Short-circuit when gh is missing so later subprocess calls are never attempted.
    if gh_path is None:
        return (
            {"ok": False, "path": None, "version": None},
            ["gh CLI binary not found on PATH."],
        )

    res = _run_gh(["gh", "--version"])
    # Preserve stderr detail when available; fall back to a generic diagnostic.
    if res.returncode != 0:
        detail = res.stderr.strip() or "gh --version exited non-zero."
        return ({"ok": False, "path": gh_path, "version": None}, [detail])

    # Keep only the first line because newer gh builds append a release URL.
    first_line = res.stdout.strip().splitlines()[0] if res.stdout.strip() else ""
    return ({"ok": True, "path": gh_path, "version": first_line}, [])


def _parse_scopes(stdout: str) -> list[str]:
    """Extract normalized token scope names from ``gh auth status`` output."""
    match = _SCOPE_LINE_RE.search(stdout)
    # Missing scope lines indicate unparsed or restricted auth status output.
    if match is None:
        return []
    raw_items = match.group(1).split(",")
    # Strip surrounding quotes emitted by gh on Windows and POSIX terminals.
    return [item.strip().strip("'\"") for item in raw_items if item.strip()]


def _check_gh_auth() -> tuple[dict[str, Any], list[str]]:
    """Verify active ``gh`` authentication and required read scopes."""
    res = _run_gh(["gh", "auth", "status"])
    # Abort early if the user is logged out or token validation fails.
    if res.returncode != 0:
        detail = res.stderr.strip() or "gh auth status failed."
        return ({"ok": False, "scopes": []}, [detail])

    # gh writes auth status to stdout or stderr depending on CLI version.
    combined = f"{res.stdout}\n{res.stderr}"
    scopes = _parse_scopes(combined)
    scope_set = set(scopes)

    errors: list[str] = []
    # Require at least one Projects v2 read scope.
    if not (_REQUIRED_PROJECT_SCOPES & scope_set):
        errors.append("Missing required gh auth scope: project or read:project.")
    # Repository scope is needed to inspect labels on linked repositories.
    if "repo" not in scope_set:
        errors.append("Missing required gh auth scope: repo.")

    return ({"ok": not errors, "scopes": scopes}, errors)


# ------------------------------------------------------------------------------
# Owner & Project Checks
# ------------------------------------------------------------------------------


def _check_owner(owner: OwnerConfig) -> tuple[dict[str, Any], list[str]]:
    """Verify configured owner login and type (``user`` vs ``org``) match GitHub."""
    res = _run_gh(["gh", "api", f"users/{owner.name}"])
    # Fail fast when the owner cannot be resolved via the GitHub REST API.
    if res.returncode != 0:
        detail = res.stderr.strip() or f"Failed to look up owner '{owner.name}'."
        return (
            {"ok": False, "value": owner.name, "owner_type": owner.type},
            [detail],
        )

    # Guard against truncated or non-JSON responses from gh api.
    try:
        payload = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        return (
            {"ok": False, "value": owner.name, "owner_type": owner.type},
            [f"Invalid JSON from gh api users/{owner.name}: {exc}"],
        )

    # Normalize GitHub's "Organization" string to match config schema's "org".
    api_type = str(payload.get("type", "")).lower()
    actual_type = "org" if api_type == "organization" else api_type
    if actual_type != owner.type:
        return (
            {"ok": False, "value": owner.name, "owner_type": owner.type},
            [
                (
                    f"Owner type mismatch for '{owner.name}': "
                    f"configured '{owner.type}', GitHub reports '{actual_type}'."
                )
            ],
        )

    return ({"ok": True, "value": owner.name, "owner_type": owner.type}, [])


def _check_project(
    owner: OwnerConfig,
    project_number: int,
) -> tuple[dict[str, Any], list[str]]:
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
        return (
            {"ok": False, "number": project_number, "id": None, "title": None},
            [detail],
        )

    # Guard against malformed JSON from gh project view.
    try:
        payload = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        return (
            {"ok": False, "number": project_number, "id": None, "title": None},
            [f"Invalid JSON from gh project view: {exc}"],
        )

    return (
        {
            "ok": True,
            "number": payload.get("number", project_number),
            "id": payload.get("id"),
            "title": payload.get("title"),
        },
        [],
    )


# ------------------------------------------------------------------------------
# Project Field & Single-Select Option Drift Checks
# ------------------------------------------------------------------------------


def _compare_single_select(
    expected_options: tuple[str, ...],
    live_field: dict[str, Any],
) -> dict[str, list[str]] | None:
    """Return missing/extra option drift for a ``single_select`` field, if any."""
    # Coerce missing/null options lists to empty so iteration is always safe.
    raw_options = live_field.get("options") or []
    live_names = [
        str(opt.get("name", "")) for opt in raw_options if isinstance(opt, dict)
    ]
    # Compute symmetric drift against the schema's ordered option tuple.
    missing = [opt for opt in expected_options if opt not in live_names]
    extra = [opt for opt in live_names if opt not in expected_options]
    if not missing and not extra:
        return None
    return {"missing": missing, "extra": extra}


def _evaluate_field_drift(
    live_map: dict[str, dict[str, Any]],
    schema: ProjectSchema,
) -> tuple[dict[str, Any], list[str]]:
    """Diff live project fields and options against the expected schema."""
    present: list[str] = []
    missing: list[str] = []
    option_mismatches: dict[str, dict[str, list[str]]] = {}

    # Walk every field declared in the schema to detect missing names or drift.
    for name, field_schema in schema.fields.items():
        if name not in live_map:
            missing.append(name)
            continue
        present.append(name)
        # Only single_select fields carry enumerated option lists.
        if field_schema.type == "single_select":
            drift = _compare_single_select(field_schema.options, live_map[name])
            if drift is not None:
                option_mismatches[name] = drift

    # Extra live fields are informational and do not trigger a check failure.
    extra = sorted(name for name in live_map if name not in schema.fields)
    errors: list[str] = []
    if missing:
        errors.append(f"Missing project fields: {', '.join(sorted(missing))}.")
    if option_mismatches:
        names = ", ".join(sorted(option_mismatches))
        errors.append(f"Single-select option mismatches on: {names}.")

    result = {
        "ok": not errors,
        "present": sorted(present),
        "missing": sorted(missing),
        "option_mismatches": option_mismatches,
        "extra": extra,
    }
    return (result, errors)


def _check_fields(
    owner: OwnerConfig,
    project_number: int,
    schema: ProjectSchema,
) -> tuple[dict[str, Any], list[str]]:
    """Compare live project fields and single-select options against the schema."""
    # Fetch the project's live field definitions as JSON.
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
    # Shared empty shape returned whenever field retrieval or parsing fails.
    empty_result: dict[str, Any] = {
        "ok": False,
        "present": [],
        "missing": [],
        "option_mismatches": {},
        "extra": [],
    }
    if res.returncode != 0:
        detail = res.stderr.strip() or "gh project field-list failed."
        return (empty_result, [detail])

    # Guard against malformed JSON from gh project field-list.
    try:
        payload = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        return (empty_result, [f"Invalid JSON from gh project field-list: {exc}"])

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
    # Query board items to infer which repositories participate in this project.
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

    # Guard against malformed JSON from gh project item-list.
    try:
        payload = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        return ([], [f"Invalid JSON from gh project item-list: {exc}"])

    repos: set[str] = set()
    # Skip draft or non-issue items that lack a content.repository field.
    for item in payload.get("items", []):
        content = item.get("content") if isinstance(item, dict) else None
        repo = content.get("repository") if isinstance(content, dict) else None
        if isinstance(repo, str) and repo.strip():
            repos.add(repo.strip())

    # Return sorted unique repo slugs for deterministic JSON output.
    return (sorted(repos), [])


def _check_single_repo_labels(
    repo: str,
    required_labels: list[str],
) -> tuple[dict[str, Any], list[str]]:
    """Check required labels for a single GitHub repository."""
    # List only label names to keep payloads small and read-only.
    res = _run_gh(["gh", "label", "list", "--repo", repo, "--json", "name"])
    if res.returncode != 0:
        detail = res.stderr.strip() or f"gh label list failed for {repo}."
        return ({"ok": False, "missing": list(required_labels)}, [detail])

    # Guard against malformed JSON from gh label list.
    try:
        payload = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        return (
            {"ok": False, "missing": list(required_labels)},
            [f"Invalid JSON from gh label list ({repo}): {exc}"],
        )

    # Collect present label names, ignoring any unexpected non-dict entries.
    present = {
        str(entry["name"])
        for entry in payload
        if isinstance(entry, dict) and "name" in entry
    }
    missing = [label for label in required_labels if label not in present]
    if missing:
        msg = f"Repo '{repo}' missing required labels: {', '.join(missing)}."
        return ({"ok": False, "missing": missing}, [msg])
    return ({"ok": True, "missing": []}, [])


def _check_labels(
    repos: list[str],
    schema: ProjectSchema,
) -> tuple[dict[str, Any], list[str]]:
    """Verify required labels (including ``blocked``) exist in every linked repo."""
    # Derive the required label contract directly from the static schema.
    required_labels = sorted(
        name for name, label_cfg in schema.labels.items() if label_cfg.required
    )
    by_repo: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    # Check each linked repository independently so all gaps are reported at once.
    for repo in repos:
        repo_result, repo_errors = _check_single_repo_labels(repo, required_labels)
        by_repo[repo] = repo_result
        errors.extend(repo_errors)

    return ({"ok": not errors, "by_repo": by_repo}, errors)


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
    errors: list[str] = []
    checks: dict[str, Any] = {}

    # Load runtime owner config and static schema before issuing any gh call.
    try:
        owner = load_runtime_config(config_path)
        owner_name = owner.name
        owner_type = owner.type
        schema = load_schema(schema_path)
    except ConfigError as exc:
        # Emit structured JSON on stdout even when config loading fails.
        emit_success(
            command="config",
            owner=owner_name,
            owner_type=owner_type,
            args={"project": project_number},
            data={"ok": False, "checks": checks, "errors": [str(exc)]},
        )
        return 1

    # --- Preflight Checks (gh CLI & Auth) ---
    gh_cli_check, gh_cli_errs = _check_gh_cli()
    checks["gh_cli"] = gh_cli_check
    errors.extend(gh_cli_errs)

    # Stop immediately if gh itself is unavailable or broken.
    if not gh_cli_check["ok"]:
        emit_success(
            command="config",
            owner=owner_name,
            owner_type=owner_type,
            args={"project": project_number},
            data={"ok": False, "checks": checks, "errors": errors},
        )
        return 1

    gh_auth_check, gh_auth_errs = _check_gh_auth()
    checks["gh_auth"] = gh_auth_check
    errors.extend(gh_auth_errs)

    # --- Owner, Project, Field Schema & Linked Repo Label Checks ---
    owner_check, owner_errs = _check_owner(owner)
    checks["owner"] = owner_check
    errors.extend(owner_errs)

    project_check, project_errs = _check_project(owner, project_number)
    checks["project"] = project_check
    errors.extend(project_errs)

    fields_check, fields_errs = _check_fields(owner, project_number, schema)
    checks["fields"] = fields_check
    errors.extend(fields_errs)

    linked_repos, repo_errs = _get_linked_repos(owner, project_number)
    checks["repos"] = {"ok": not repo_errs, "linked": linked_repos}
    errors.extend(repo_errs)

    labels_check, labels_errs = _check_labels(linked_repos, schema)
    checks["labels"] = labels_check
    errors.extend(labels_errs)

    # Aggregate final status and emit the unified JSON envelope to stdout.
    overall_ok = not errors
    emit_success(
        command="config",
        owner=owner_name,
        owner_type=owner_type,
        args={"project": project_number},
        data={"ok": overall_ok, "checks": checks, "errors": errors},
    )
    return 0 if overall_ok else 1
