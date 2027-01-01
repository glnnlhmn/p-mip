"""Path: src/p_mip/errors.py

Typed exceptions mapped to structured JSON error codes and exit codes.
"""

from __future__ import annotations

from typing import Any


class PMipError(Exception):
    """Base exception for runtime failures emitting the stderr JSON error envelope."""

    code: str = "GH_API_ERROR"
    exit_code: int = 1

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = dict(details) if details is not None else {}


class GhNotFoundError(PMipError):
    code = "GH_NOT_FOUND"


class GhAuthError(PMipError):
    code = "GH_AUTH_ERROR"


class GhApiError(PMipError):
    code = "GH_API_ERROR"


class GhInvalidJsonError(PMipError):
    code = "GH_INVALID_JSON"


class ConfigInvalidError(PMipError):
    code = "CONFIG_INVALID"
