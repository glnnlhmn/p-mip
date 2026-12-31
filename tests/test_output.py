"""Path: tests/test_output.py

Unit, regression, and integrity tests for p_mip.output JSON envelope helpers.
"""

from __future__ import annotations

import inspect
import io
import json
from datetime import datetime
from typing import Any

import pytest

from p_mip import __version__ as pmip_version
from p_mip import output
from p_mip.errors import PMipError
from p_mip.output import SCHEMA_VERSION, emit_error, emit_success

__version__ = "1.0.0+build.2"

_EXPECTED_SUCCESS_PARAMS: tuple[tuple[str, Any], ...] = (
    ("command", inspect.Parameter.empty),
    ("owner", inspect.Parameter.empty),
    ("owner_type", inspect.Parameter.empty),
    ("args", inspect.Parameter.empty),
    ("data", inspect.Parameter.empty),
    ("stream", None),
    ("pretty", False),
)
_EXPECTED_ERROR_PARAMS: tuple[tuple[str, Any], ...] = (
    ("command", inspect.Parameter.empty),
    ("error", inspect.Parameter.empty),
    ("stream", None),
    ("pretty", False),
)


# ==============================================================================
# GROUP 1: Smoke & Primary Entrypoints
# Note: Verifies the standard success envelope structure and single-line JSON.
# ==============================================================================


@pytest.mark.unit
@pytest.mark.smoke
def test_emit_success_envelope_structure() -> None:
    """Verify emit_success writes the standard meta and data envelope as one line."""
    # Arrange
    buffer = io.StringIO()
    args: dict[str, Any] = {"project": 5, "limit": 20}
    data = {"items": [{"number": 1}]}

    # Act
    emit_success(
        command="get",
        owner="glnnlhmn",
        owner_type="user",
        args=args,
        data=data,
        stream=buffer,
    )

    # Assert
    raw = buffer.getvalue()
    assert raw.endswith("\n")
    assert "\n" not in raw.rstrip("\n")

    payload = json.loads(raw)
    assert set(payload) == {"meta", "data"}
    assert payload["data"] == data

    meta = payload["meta"]
    assert set(meta) == {
        "tool",
        "version",
        "schema_version",
        "command",
        "owner",
        "owner_type",
        "generated_at",
        "args",
    }
    assert meta["tool"] == "p-mip"
    assert meta["version"] == pmip_version
    assert meta["schema_version"] == "1.0"
    assert meta["command"] == "get"
    assert meta["owner"] == "glnnlhmn"
    assert meta["owner_type"] == "user"
    assert isinstance(meta["generated_at"], str)
    assert meta["args"] == args


# ==============================================================================
# GROUP 2: Core Logic & Happy Paths
# Note: Covers error envelope shape, raw key casing, None data, stdout default,
# and Issue #24 pretty=True/False formatting (TC-13, TC-14, TC-15).
# ==============================================================================


@pytest.mark.unit
def test_emit_error_envelope_structure() -> None:
    """Verify emit_error serializes meta and PMipError fields to the target stream."""
    # Arrange
    buffer = io.StringIO()
    err = PMipError("API rate limited", details={"status": 429, "retry_after": 60})

    # Act
    emit_error(command="get", error=err, stream=buffer)

    # Assert
    payload = json.loads(buffer.getvalue())
    assert set(payload) == {"meta", "error"}
    assert set(payload["meta"]) == {
        "tool",
        "version",
        "schema_version",
        "command",
        "generated_at",
    }
    assert payload["meta"]["tool"] == "p-mip"
    assert payload["meta"]["version"] == pmip_version
    assert payload["meta"]["schema_version"] == "1.0"
    assert payload["meta"]["command"] == "get"
    assert payload["error"] == {
        "code": "GH_API_ERROR",
        "message": "API rate limited",
        "details": {"status": 429, "retry_after": 60},
    }


@pytest.mark.unit
def test_emit_success_preserves_raw_casing() -> None:
    """Verify CamelCase and snake_case keys pass through without renaming."""
    buffer = io.StringIO()
    data = {"fieldValue": {"snake_key": 1, "PascalCase": True, "camelCase": "ok"}}

    emit_success(
        command="get",
        owner="glnnlhmn",
        owner_type="user",
        args={"rawFlag": True, "snake_arg": "v"},
        data=data,
        stream=buffer,
    )

    payload = json.loads(buffer.getvalue())
    assert payload["data"] == data
    assert payload["meta"]["args"] == {"rawFlag": True, "snake_arg": "v"}


@pytest.mark.unit
def test_emit_success_handles_none_data() -> None:
    """Verify data=None preserves the data key as JSON null."""
    buffer = io.StringIO()

    emit_success(
        command="config",
        owner="glnnlhmn",
        owner_type="user",
        args={},
        data=None,
        stream=buffer,
    )

    raw = buffer.getvalue()
    assert '"data": null' in raw
    payload = json.loads(raw)
    assert "data" in payload
    assert payload["data"] is None


@pytest.mark.unit
def test_emit_success_defaults_to_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify stream=None writes success output to sys.stdout and not stderr."""
    emit_success(
        command="config",
        owner="glnnlhmn",
        owner_type="user",
        args={},
        data={"ok": True},
        stream=None,
    )

    captured = capsys.readouterr()
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert payload["data"] == {"ok": True}


@pytest.mark.unit
def test_emit_success_pretty_true_indents_valid_json() -> None:
    """Verify TC-13: pretty=True emits valid 2-space indented JSON on emit_success."""
    buffer = io.StringIO()

    emit_success(
        command="get",
        owner="glnnlhmn",
        owner_type="user",
        args={"project": 5},
        data={"items": [{"number": 24}]},
        stream=buffer,
        pretty=True,
    )

    raw = buffer.getvalue()
    assert raw.endswith("\n")
    assert "\n  " in raw
    assert raw == json.dumps(json.loads(raw), indent=2) + "\n"


@pytest.mark.unit
def test_emit_error_pretty_true_indents_valid_json() -> None:
    """Verify TC-14: pretty=True emits valid 2-space indented JSON on emit_error."""
    buffer = io.StringIO()
    err = PMipError("boom", details={"status": 500})

    emit_error(command="get", error=err, stream=buffer, pretty=True)

    raw = buffer.getvalue()
    assert raw.endswith("\n")
    assert "\n  " in raw
    assert raw == json.dumps(json.loads(raw), indent=2) + "\n"


@pytest.mark.unit
def test_emit_error_default_is_single_line_raw_json() -> None:
    """Verify TC-15: emit_error defaults to compact single-line JSON."""
    buffer = io.StringIO()
    err = PMipError("boom", details={"retry": False})

    emit_error(command="get", error=err, stream=buffer)

    raw = buffer.getvalue()
    assert raw.endswith("\n")
    stripped = raw.rstrip("\n")
    assert "\n" not in stripped
    assert stripped == json.dumps(json.loads(stripped))


# ==============================================================================
# GROUP 3: Edge Cases & Boundary Conditions
# Note: Covers empty containers, UTC ISO-8601 format, UTF-8, stream isolation,
# and pretty=True Unicode round-trip (TC-16).
# ==============================================================================


@pytest.mark.unit
@pytest.mark.regression
@pytest.mark.parametrize("empty_data", [{}, []])
def test_emit_success_handles_empty_data(empty_data: dict[str, Any] | list[Any]) -> None:
    """Verify empty dict and list payloads retain the data key in JSON output."""
    buffer = io.StringIO()

    emit_success(
        command="get",
        owner="glnnlhmn",
        owner_type="user",
        args={},
        data=empty_data,
        stream=buffer,
    )

    payload = json.loads(buffer.getvalue())
    assert "data" in payload
    assert payload["data"] == empty_data


@pytest.mark.unit
@pytest.mark.regression
def test_generated_at_is_utc_iso8601() -> None:
    """Verify meta.generated_at ends with Z and parses as UTC ISO-8601."""
    buffer = io.StringIO()

    emit_success(
        command="get",
        owner="glnnlhmn",
        owner_type="user",
        args={},
        data={},
        stream=buffer,
    )

    generated_at = json.loads(buffer.getvalue())["meta"]["generated_at"]
    assert isinstance(generated_at, str)
    assert generated_at.endswith("Z")
    # Raises ValueError if timestamp does not match exact UTC format.
    parsed = datetime.strptime(generated_at, "%Y-%m-%dT%H:%M:%SZ")
    assert parsed.strftime("%Y-%m-%dT%H:%M:%SZ") == generated_at


@pytest.mark.unit
@pytest.mark.regression
def test_emit_success_utf8_roundtrip() -> None:
    """Verify em-dash and accented Unicode strings round-trip via json.loads."""
    buffer = io.StringIO()
    data = {"title": "Sprint 2 — résumé & café", "note": "naïve façade"}

    emit_success(
        command="get",
        owner="glnnlhmn",
        owner_type="user",
        args={"query": "café"},
        data=data,
        stream=buffer,
    )

    payload = json.loads(buffer.getvalue())
    assert payload["data"] == data
    assert payload["meta"]["args"] == {"query": "café"}


@pytest.mark.unit
@pytest.mark.regression
def test_emit_error_never_writes_to_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify emit_error with stream=None writes only to stderr."""
    err = PMipError("boom")

    emit_error(command="get", error=err, stream=None)

    captured = capsys.readouterr()
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["error"]["message"] == "boom"


@pytest.mark.unit
@pytest.mark.regression
def test_emit_success_is_single_line_raw_json() -> None:
    """Verify emitted success JSON contains no embedded newlines or pretty indent."""
    buffer = io.StringIO()

    emit_success(
        command="branches",
        owner="glnnlhmn",
        owner_type="user",
        args={"repo": "p-mip"},
        data={"branches": ["main", "feat/output"]},
        stream=buffer,
    )

    stripped = buffer.getvalue().strip()
    assert "\n" not in stripped
    assert "\r" not in stripped
    assert "\n " not in stripped
    assert stripped == json.dumps(json.loads(stripped))


@pytest.mark.regression
def test_emit_success_and_error_pretty_utf8_roundtrip() -> None:
    """Verify TC-16: pretty=True preserves Unicode strings on both serializers."""
    success_buf = io.StringIO()
    error_buf = io.StringIO()
    text = "Sprint 3 — café & façade"

    emit_success(
        command="get",
        owner="glnnlhmn",
        owner_type="user",
        args={"query": text},
        data={"note": text},
        stream=success_buf,
        pretty=True,
    )
    emit_error(
        command="get",
        error=PMipError(text, details={"note": text}),
        stream=error_buf,
        pretty=True,
    )

    success_raw = success_buf.getvalue()
    error_raw = error_buf.getvalue()
    assert "\n  " in success_raw
    assert "\n  " in error_raw
    assert json.loads(success_raw)["data"]["note"] == text
    assert json.loads(error_raw)["error"]["message"] == text
    assert json.loads(error_raw)["error"]["details"]["note"] == text


# ==============================================================================
# GROUP 4: Error Handling & Validation Failures
# Note: Ensures emit_success and emit_error strictly require keyword arguments.
# ==============================================================================


@pytest.mark.unit
@pytest.mark.regression
def test_emit_functions_reject_positional_args() -> None:
    """Verify passing positional arguments to emit_success or emit_error raises TypeError."""
    # Assign to Any so mypy validates runtime enforcement without type: ignore.
    success_fn: Any = emit_success
    error_fn: Any = emit_error

    with pytest.raises(TypeError):
        success_fn("get", "glnnlhmn", "user", {}, {})

    with pytest.raises(TypeError):
        error_fn("get", PMipError("boom"))


# ==============================================================================
# GROUP 6: Integrity & Invariants
# Note: Verifies SCHEMA_VERSION and keyword-only public function signatures.
# ==============================================================================


@pytest.mark.unit
@pytest.mark.integrity
def test_output_module_interface_contract() -> None:
    """Verify p_mip.output exposes expected constant and keyword-only signatures."""
    assert SCHEMA_VERSION == "1.0"
    assert output.SCHEMA_VERSION == "1.0"
    assert callable(output.emit_success)
    assert callable(output.emit_error)

    for func, expected in (
        (output.emit_success, _EXPECTED_SUCCESS_PARAMS),
        (output.emit_error, _EXPECTED_ERROR_PARAMS),
    ):
        sig = inspect.signature(func)
        actual = tuple((name, param.default) for name, param in sig.parameters.items())
        assert actual == expected
        for param in sig.parameters.values():
            assert param.kind is inspect.Parameter.KEYWORD_ONLY
