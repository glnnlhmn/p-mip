"""Path: src/p_mip/config.py

Configuration loader, owner resolver, and static schema validator for p-mip.

Operational Role:
    Separates per-user runtime configuration (config/p_mip.toml) from the
    portable project schema contract (config/p_mip.schema.toml). Resolves
    owner settings using explicit precedence (CLI flags > environment variables
    > config/p_mip.toml > pyproject.toml [tool.p_mip]) and validates TOML
    sections into immutable, typed dataclasses using pure stdlib modules.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__version__ = "1.0.0+build.2"

__all__ = [
    "ConfigError",
    "FieldSchema",
    "LabelSchema",
    "OwnerConfig",
    "ProjectSchema",
    "ViewSchema",
    "load_runtime_config",
    "load_schema",
    "resolve_owner",
]

# ------------------------------------------------------------------------------
# Defaults & Validation Constants
# ------------------------------------------------------------------------------

DEFAULT_RUNTIME_CONFIG = Path("config/p_mip.toml")
DEFAULT_SCHEMA_CONFIG = Path("config/p_mip.schema.toml")
DEFAULT_PYPROJECT_PATH = Path("pyproject.toml")

# GitHub Projects v2 supports only personal accounts and organizations as owners.
VALID_OWNER_TYPES = frozenset({"user", "org"})
SUPPORTED_FIELD_TYPES = frozenset({"single_select", "text", "number", "date"})
# GitHub label API expects a 6-character RGB hex string without a leading '#'.
HEX_COLOR_RE = re.compile(r"^[0-9A-Fa-f]{6}$")


# ------------------------------------------------------------------------------
# Exceptions & Immutable Config Models
# ------------------------------------------------------------------------------


class ConfigError(ValueError):
    """Raised when runtime configuration or project schema validation fails."""


@dataclass(frozen=True)
class OwnerConfig:
    """Immutable GitHub account or organization owner settings.

    Attributes:
        name: GitHub login or organization slug.
        type: Account kind; either ``"user"`` or ``"org"``.
    """

    name: str
    type: str


@dataclass(frozen=True)
class FieldSchema:
    """Immutable definition for a single GitHub Project v2 custom field.

    Attributes:
        type: Supported field type (single_select, text, number, or date).
        options: Ordered option labels for ``single_select`` fields; empty otherwise.
    """

    type: str
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class ViewSchema:
    """Immutable reference definition for a saved GitHub Project v2 view.

    Views are treated as suggestion-only metadata because GitHub's GraphQL API
    does not currently expose full view creation/mutation parity.
    """

    name: str
    layout: str
    filter: str
    group_by: tuple[str, ...]
    sort_by: tuple[str, ...]
    visible_fields: tuple[str, ...]


@dataclass(frozen=True)
class LabelSchema:
    """Immutable contract for a repository label."""

    color: str
    required: bool
    description: str


@dataclass(frozen=True)
class ProjectSchema:
    """Immutable contract loaded from config/p_mip.schema.toml."""

    auto_add: bool
    issue_status_sync: bool
    fields: dict[str, FieldSchema]
    workflows: dict[str, Any]
    views: dict[str, ViewSchema]
    labels: dict[str, LabelSchema]


# ------------------------------------------------------------------------------
# Internal Helpers
# ------------------------------------------------------------------------------


def _read_toml(path: Path) -> dict[str, Any]:
    """Read and parse a TOML file in binary mode.

    Binary mode is required by ``tomllib.load`` and transparently handles both
    LF and CRLF line endings across Windows and POSIX checkouts.
    """
    if not path.is_file():
        raise ConfigError(f"Configuration file not found: {path}")
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"Malformed TOML in {path}: {exc}") from exc


def _clean_str(value: str | None) -> str | None:
    """Return stripped non-empty string or None for blank/unset inputs."""
    if value is None:
        return None
    stripped = value.strip()
    # Treat whitespace-only overrides (e.g. blank env vars) as unset so lower
    # precedence sources remain eligible during owner resolution.
    return stripped or None


def _validate_owner_type(owner_type: str) -> str:
    """Validate owner type against the supported GitHub account types."""
    if owner_type not in VALID_OWNER_TYPES:
        allowed = ", ".join(sorted(VALID_OWNER_TYPES))
        raise ConfigError(
            f"Invalid owner type {owner_type!r}; expected one of: {allowed}"
        )
    return owner_type


def _read_optional_owner_file(
    path: Path,
    section_keys: tuple[str, ...],
    name_key: str,
    type_key: str,
) -> tuple[str | None, str | None]:
    """Read optional owner name/type from a TOML file if it exists.

    Missing files or non-table intermediate sections return ``(None, None)``
    so ``resolve_owner`` can fall through cleanly to the next source.
    """
    if not path.is_file():
        return None, None
    data: Any = _read_toml(path)
    for key in section_keys:
        if not isinstance(data, dict):
            return None, None
        data = data.get(key)
    if not isinstance(data, dict):
        return None, None
    name = (
        _clean_str(data.get(name_key)) if isinstance(data.get(name_key), str) else None
    )
    owner_type = (
        _clean_str(data.get(type_key)) if isinstance(data.get(type_key), str) else None
    )
    return name, owner_type


def _validate_fields(raw_fields: Any) -> dict[str, FieldSchema]:
    """Validate ``[project.fields]`` definitions into ``FieldSchema`` objects."""
    if not isinstance(raw_fields, dict) or not raw_fields:
        raise ConfigError("Schema is missing required section: [project.fields]")
    fields: dict[str, FieldSchema] = {}
    for field_name, spec in raw_fields.items():
        if not isinstance(spec, dict):
            raise ConfigError(f"Field {field_name!r} must be a table.")
        field_type = spec.get("type")
        if field_type not in SUPPORTED_FIELD_TYPES:
            allowed = ", ".join(sorted(SUPPORTED_FIELD_TYPES))
            raise ConfigError(
                f"Unsupported type {field_type!r} for field {field_name!r}; expected: {allowed}"
            )
        options_raw = spec.get("options", [])
        if field_type == "single_select":
            # A single_select field without options cannot be provisioned usefully.
            if not isinstance(options_raw, list) or not options_raw:
                raise ConfigError(
                    f"single_select field {field_name!r} must define options."
                )
            fields[field_name] = FieldSchema(
                type=field_type, options=tuple(str(o) for o in options_raw)
            )
        else:
            fields[field_name] = FieldSchema(type=field_type)
    return fields


def _validate_workflows(raw_workflows: Any) -> dict[str, Any]:
    """Validate ``[project.workflows]`` boolean and inline-table entries.

    Supports both simple toggles (``auto_close_issue = true``) and structured
    tables (``auto_add_to_project = { enabled = true, filter = "..." }``).
    """
    if not isinstance(raw_workflows, dict) or not raw_workflows:
        raise ConfigError("Schema is missing required section: [project.workflows]")
    workflows: dict[str, Any] = {}
    for name, value in raw_workflows.items():
        if isinstance(value, bool):
            workflows[name] = value
        elif isinstance(value, dict):
            if not isinstance(value.get("enabled"), bool):
                raise ConfigError(
                    f"Workflow {name!r} table must include boolean 'enabled'."
                )
            # Shallow copy prevents external mutation from altering loaded state.
            workflows[name] = dict(value)
        else:
            raise ConfigError(f"Workflow {name!r} must be a boolean or inline table.")
    return workflows


def _validate_views(raw_views: Any) -> dict[str, ViewSchema]:
    """Parse optional ``[project.views]`` reference definitions."""
    if raw_views is None:
        return {}
    if not isinstance(raw_views, dict):
        raise ConfigError("[project.views] must be a table when present.")
    views: dict[str, ViewSchema] = {}
    for view_key, spec in raw_views.items():
        if not isinstance(spec, dict):
            raise ConfigError(f"View {view_key!r} must be a table.")
        views[view_key] = ViewSchema(
            name=str(spec.get("name", view_key)),
            layout=str(spec.get("layout", "")),
            filter=str(spec.get("filter", "")),
            group_by=tuple(str(item) for item in spec.get("group_by", ())),
            sort_by=tuple(str(item) for item in spec.get("sort_by", ())),
            visible_fields=tuple(str(item) for item in spec.get("visible_fields", ())),
        )
    return views


def _validate_labels(raw_labels: Any) -> dict[str, LabelSchema]:
    """Validate ``[repo.labels]`` entries including 6-character hex colors."""
    if not isinstance(raw_labels, dict) or not raw_labels:
        raise ConfigError("Schema is missing required section: [repo.labels]")
    labels: dict[str, LabelSchema] = {}
    for label_name, spec in raw_labels.items():
        if not isinstance(spec, dict):
            raise ConfigError(f"Label {label_name!r} must be a table.")
        color = str(spec.get("color", ""))
        if not HEX_COLOR_RE.match(color):
            raise ConfigError(
                f"Label {label_name!r} has invalid 6-char hex color: {color!r}"
            )
        required = spec.get("required")
        if not isinstance(required, bool):
            raise ConfigError(f"Label {label_name!r} must define boolean 'required'.")
        labels[label_name] = LabelSchema(
            color=color,
            required=required,
            description=str(spec.get("description", "")),
        )
    return labels


# ------------------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------------------


def load_runtime_config(config_path: Path = DEFAULT_RUNTIME_CONFIG) -> OwnerConfig:
    """Load and validate owner settings from ``config/p_mip.toml``.

    Unlike ``resolve_owner``, this function requires ``config_path`` to exist
    and contain a valid ``[owner]`` table.
    """
    data = _read_toml(config_path)
    owner_section = data.get("owner")
    if not isinstance(owner_section, dict):
        raise ConfigError(f"Missing required [owner] section in {config_path}")
    name = (
        _clean_str(owner_section.get("name"))
        if isinstance(owner_section.get("name"), str)
        else None
    )
    owner_type = (
        _clean_str(owner_section.get("type"))
        if isinstance(owner_section.get("type"), str)
        else None
    )
    if not name or not owner_type:
        raise ConfigError(
            f"[owner] in {config_path} must define non-empty 'name' and 'type'."
        )
    return OwnerConfig(name=name, type=_validate_owner_type(owner_type))


def resolve_owner(
    cli_owner: str | None = None,
    cli_owner_type: str | None = None,
    config_path: Path = DEFAULT_RUNTIME_CONFIG,
    pyproject_path: Path = DEFAULT_PYPROJECT_PATH,
) -> OwnerConfig:
    """Resolve owner name and type using explicit precedence.

    Precedence (highest to lowest):
        1. Explicit CLI flags (``cli_owner`` / ``cli_owner_type``)
        2. Environment variables (``GH_PROJECT_OWNER`` / ``GH_PROJECT_OWNER_TYPE``)
        3. Per-user runtime config (``config/p_mip.toml`` ``[owner]``)
        4. Repository fallback (``pyproject.toml`` ``[tool.p_mip]``)
    """
    rt_name, rt_type = _read_optional_owner_file(
        config_path, ("owner",), "name", "type"
    )
    py_name, py_type = _read_optional_owner_file(
        pyproject_path,
        ("tool", "p_mip"),
        "owner_name",
        "owner_type",
    )

    name = (
        _clean_str(cli_owner)
        or _clean_str(os.environ.get("GH_PROJECT_OWNER"))
        or rt_name
        or py_name
    )
    owner_type = (
        _clean_str(cli_owner_type)
        or _clean_str(os.environ.get("GH_PROJECT_OWNER_TYPE"))
        or rt_type
        or py_type
    )

    if not name or not owner_type:
        raise ConfigError(
            "Unable to resolve GitHub project owner. Set --owner/--owner-type, "
            "GH_PROJECT_OWNER/GH_PROJECT_OWNER_TYPE, config/p_mip.toml, or "
            "pyproject.toml [tool.p_mip]."
        )
    return OwnerConfig(name=name, type=_validate_owner_type(owner_type))


def load_schema(schema_path: Path = DEFAULT_SCHEMA_CONFIG) -> ProjectSchema:
    """Load and validate static project schema from ``config/p_mip.schema.toml``.

    Validates required sections (``[project]``, ``[project.fields]``,
    ``[project.workflows]``, ``[repo.labels]``) and parses optional
    ``[project.views]`` into immutable dataclasses.
    """
    data = _read_toml(schema_path)
    project = data.get("project")
    if not isinstance(project, dict):
        raise ConfigError(
            f"Schema is missing required section: [project] in {schema_path}"
        )

    repo = data.get("repo")
    raw_labels = repo.get("labels") if isinstance(repo, dict) else None

    return ProjectSchema(
        auto_add=bool(project.get("auto_add", False)),
        issue_status_sync=bool(project.get("issue_status_sync", False)),
        fields=_validate_fields(project.get("fields")),
        workflows=_validate_workflows(project.get("workflows")),
        views=_validate_views(project.get("views")),
        labels=_validate_labels(raw_labels),
    )
