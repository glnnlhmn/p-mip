"""Path: src/p_mip/output.py

Standardized raw JSON envelope serializer for stdout and stderr.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from typing import Any

from p_mip import __version__
from p_mip.errors import PMipError

SCHEMA_VERSION = "1.0"


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dump_json(payload: dict[str, Any], *, pretty: bool) -> str:
    indent = 2 if pretty else None
    return json.dumps(payload, indent=indent) + "\n"


def emit_success(
    *,
    command: str,
    owner: str,
    owner_type: str,
    args: dict[str, Any],
    data: Any,
    stream: Any = None,
    pretty: bool = False,
) -> None:
    """Write the standard success envelope as raw JSON to stdout."""
    payload = {
        "meta": {
            "tool": "p-mip",
            "version": __version__,
            "schema_version": SCHEMA_VERSION,
            "command": command,
            "owner": owner,
            "owner_type": owner_type,
            "generated_at": _utc_now_iso(),
            "args": args,
        },
        "data": data,
    }
    target = stream if stream is not None else sys.stdout
    target.write(_dump_json(payload, pretty=pretty))


def emit_error(
    *,
    command: str,
    error: PMipError,
    stream: Any = None,
    pretty: bool = False,
) -> None:
    """Write the standard error envelope as raw JSON to stderr."""
    payload = {
        "meta": {
            "tool": "p-mip",
            "version": __version__,
            "schema_version": SCHEMA_VERSION,
            "command": command,
            "generated_at": _utc_now_iso(),
        },
        "error": {
            "code": error.code,
            "message": error.message,
            "details": error.details,
        },
    }
    target = stream if stream is not None else sys.stderr
    target.write(_dump_json(payload, pretty=pretty))
