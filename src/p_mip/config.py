"""Path: src/p_mip/config.py

Pure TOML configuration loading using stdlib tomllib.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from p_mip.errors import ConfigInvalidError

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "p-mip" / "config.toml"
VALID_OWNER_TYPES = frozenset({"user", "org"})


@dataclass(frozen=True)
class PMipConfig:
    owner: str
    owner_type: str = "user"
    config_path: Path | None = None
    fields: dict[str, dict[str, Any]] = field(default_factory=dict)
    required_labels: tuple[str, ...] = ("blocked",)


def _load_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except OSError as exc:
        raise ConfigInvalidError(
            f"Unable to read config file: {path}",
            details={"path": str(path), "os_error": str(exc)},
        ) from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigInvalidError(
            f"Invalid TOML syntax in {path}: {exc}",
            details={"path": str(path)},
        ) from exc
    return data


def load_config(config_arg: str | None = None) -> PMipConfig:
    """Resolve configuration from CLI --config, environment variables, and TOML."""
    explicit_path = config_arg or os.environ.get("P_MIP_CONFIG")
    resolved_path: Path | None = None
    raw: dict[str, Any] = {}

    if explicit_path:
        resolved_path = Path(explicit_path).expanduser()
        if not resolved_path.is_file():
            raise ConfigInvalidError(
                f"Config file not found: {resolved_path}",
                details={"path": str(resolved_path)},
            )
        raw = _load_toml(resolved_path)
    elif DEFAULT_CONFIG_PATH.is_file():
        resolved_path = DEFAULT_CONFIG_PATH
        raw = _load_toml(resolved_path)

    owner_section = raw.get("owner", {})
    if not isinstance(owner_section, dict):
        raise ConfigInvalidError("TOML [owner] section must be a table.")

    owner = os.environ.get("GH_PROJECT_OWNER") or str(owner_section.get("name", "")).strip()
    owner_type = (
        os.environ.get("GH_PROJECT_OWNER_TYPE")
        or str(owner_section.get("type", "user")).strip().lower()
    )
    if owner_type not in VALID_OWNER_TYPES:
        raise ConfigInvalidError(
            f"Invalid owner_type '{owner_type}'. Expected 'user' or 'org'.",
            details={"owner_type": owner_type},
        )

    fields_raw = raw.get("fields", {})
    if not isinstance(fields_raw, dict):
        raise ConfigInvalidError("TOML [fields] section must be a table.")

    labels_raw = raw.get("labels", {})
    if not isinstance(labels_raw, dict):
        raise ConfigInvalidError("TOML [labels] section must be a table.")
    required_labels = tuple(str(lbl) for lbl in labels_raw.get("required", ["blocked"]))

    return PMipConfig(
        owner=owner,
        owner_type=owner_type,
        config_path=resolved_path,
        fields=fields_raw,
        required_labels=required_labels,
    )
