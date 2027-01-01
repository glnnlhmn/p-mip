"""Path: tests/test_errors.py

Unit, regression, and integrity tests for p_mip.errors exception hierarchy.
"""

from __future__ import annotations

import inspect
import io
import json
from typing import Any

import pytest

from p_mip import errors
from p_mip.errors import (
    ConfigInvalidError,
    GhApiError,
    GhAuthError,
    GhInvalidJsonError,
    GhNotFoundError,
    PMipError,
)
from p_mip.output import emit_error

__version__ = "1.0.0+build.1"

_EXPECTED_SUBCLASSES: tuple[tuple[type[PMipError], str], ...] = (
    (GhNotFoundError, "GH_NOT_FOUND"),
    (GhAuthError, "GH_AUTH_ERROR"),
    (GhApiError, "GH_API_ERROR"),
    (GhInvalidJsonError, "GH_INVALID_JSON"),
    (ConfigInvalidError, "CONFIG_INVALID"),
)
_EXPECTED_CLASS_NAMES: frozenset[str] = frozenset(
    {"PMipError", *(cls.__name__ for cls, _ in _EXPECTED_SUBCLASSES)}
)


# ==============================================================================
# GROUP 1: Smoke & Primary Entrypoints
# Note: Verifies base PMipError attribute storage and default error codes.
# ==============================================================================


@pytest.mark.unit
@pytest.mark.smoke
def test_pmip_error_stores_code_message_details() -> None:
    """Verify PMipError stores message, details, and default code/exit_code."""
    # Arrange
    message = "GitHub request failed"
    details: dict[str, Any] = {"status": 502, "retryable": True}

    # Act
    err = PMipError(message, details=details)

    # Assert
    assert err.code == "GH_API_ERROR"
    assert err.exit_code == 1
    assert err.message == message
    assert err.details == details


# ==============================================================================
# GROUP 2: Core Logic & Happy Paths
# Note: Verifies default details initialization and string rendering.
# ==============================================================================


@pytest.mark.unit
def test_pmip_error_defaults_details_to_empty_dict() -> None:
    """Verify omitting details initializes an empty dict rather than None."""
    err = PMipError("missing details")

    assert err.details == {}
    assert err.details is not None


@pytest.mark.unit
def test_pmip_error_str_returns_message() -> None:
    """Verify str(err) returns the original error message verbatim."""
    message = "unexpected error payload"
    err = PMipError(message)

    assert str(err) == message


# ==============================================================================
# GROUP 3: Edge Cases & Boundary Conditions
# Note: Covers subclass codes, None/empty/UTF-8 inputs, and instance isolation.
# ==============================================================================


@pytest.mark.unit
@pytest.mark.regression
def test_gh_not_found_error_code_and_exit_code() -> None:
    """Verify GhNotFoundError exposes GH_NOT_FOUND and exit_code 1."""
    err = GhNotFoundError("gh CLI not found")

    assert err.code == "GH_NOT_FOUND"
    assert err.exit_code == 1


@pytest.mark.unit
@pytest.mark.regression
def test_gh_auth_error_code_and_exit_code() -> None:
    """Verify GhAuthError exposes GH_AUTH_ERROR and exit_code 1."""
    err = GhAuthError("authentication required")

    assert err.code == "GH_AUTH_ERROR"
    assert err.exit_code == 1


@pytest.mark.unit
@pytest.mark.regression
def test_gh_api_error_code_and_exit_code() -> None:
    """Verify GhApiError exposes GH_API_ERROR and exit_code 1."""
    err = GhApiError("API call failed")

    assert err.code == "GH_API_ERROR"
    assert err.exit_code == 1


@pytest.mark.unit
@pytest.mark.regression
def test_gh_invalid_json_error_code_and_exit_code() -> None:
    """Verify GhInvalidJsonError exposes GH_INVALID_JSON and exit_code 1."""
    err = GhInvalidJsonError("invalid JSON response")

    assert err.code == "GH_INVALID_JSON"
    assert err.exit_code == 1


@pytest.mark.unit
@pytest.mark.regression
def test_config_invalid_error_code_and_exit_code() -> None:
    """Verify ConfigInvalidError exposes CONFIG_INVALID and exit_code 1."""
    err = ConfigInvalidError("invalid p_mip.toml")

    assert err.code == "CONFIG_INVALID"
    assert err.exit_code == 1


@pytest.mark.unit
@pytest.mark.regression
def test_pmip_error_explicit_none_details_normalizes_to_empty_dict() -> None:
    """Verify explicit details=None normalizes to an empty dict."""
    err = PMipError("explicit none", details=None)

    assert err.details == {}
    assert err.details is not None


@pytest.mark.unit
def test_pmip_error_empty_message_preserved() -> None:
    """Verify an empty message string is preserved on message and str()."""
    err = PMipError("")

    assert err.message == ""
    assert str(err) == ""


@pytest.mark.unit
def test_pmip_error_preserves_utf8_message_and_nested_details() -> None:
    """Verify non-ASCII UTF-8 text and nested detail mappings are preserved."""
    # Arrange
    message = "Échec de requête: 日本語 🚀"
    details: dict[str, Any] = {
        "repo": "glnnlhmn/p-mip",
        "nested": {"note": "café", "items": [1, "α", {"ok": False}]},
    }

    # Act
    err = PMipError(message, details=details)

    # Assert
    assert err.message == message
    assert str(err) == message
    assert err.details == details


@pytest.mark.unit
@pytest.mark.regression
def test_pmip_error_details_not_shared_across_instances() -> None:
    """Verify default details dicts are isolated across omitted and None calls."""
    # Arrange
    err_omitted_a = PMipError("omitted a")
    err_omitted_b = PMipError("omitted b")
    err_none_a = PMipError("none a", details=None)
    err_none_b = PMipError("none b", details=None)

    # Act
    err_omitted_a.details["mutated"] = True
    err_none_a.details["mutated"] = True

    # Assert
    assert err_omitted_b.details == {}
    assert err_none_b.details == {}


@pytest.mark.unit
@pytest.mark.parametrize(("error_cls", "expected_code"), _EXPECTED_SUBCLASSES)
def test_subclasses_catchable_as_pmip_error_with_args(
    error_cls: type[PMipError],
    expected_code: str,
) -> None:
    """Verify each subclass is catchable as PMipError with expected args tuple."""
    message = f"failure for {expected_code}"

    with pytest.raises(PMipError) as exc_info:
        raise error_cls(message)

    assert exc_info.value.args == (message,)
    assert exc_info.value.code == expected_code


@pytest.mark.unit
@pytest.mark.regression
@pytest.mark.parametrize("initial", [{"status": 502}, {}])
def test_pmip_error_copies_caller_details(initial: dict[str, Any]) -> None:
    """Verify TC-13: later edits to a caller's dict do not change the error envelope."""
    details = dict(initial)
    err = PMipError("request failed", details=details)
    details["status"] = 200

    stream = io.StringIO()
    emit_error(command="get", error=err, stream=stream)
    assert json.loads(stream.getvalue())["error"]["details"] == initial

    err.details["status"] = 503
    assert details["status"] == 200


# ==============================================================================
# GROUP 4: Error Handling & Validation Failures
# Note: Verifies inheritance guarantees and strict keyword-only details input.
# ==============================================================================


@pytest.mark.unit
@pytest.mark.regression
def test_all_errors_inherit_from_pmip_error() -> None:
    """Verify all five domain error subclasses inherit from PMipError and Exception."""
    for error_cls, _ in _EXPECTED_SUBCLASSES:
        assert issubclass(error_cls, PMipError)
        assert issubclass(error_cls, Exception)


@pytest.mark.unit
@pytest.mark.regression
def test_pmip_error_rejects_positional_details() -> None:
    """Verify passing details positionally raises TypeError."""
    # Assign to Any so mypy validates runtime enforcement without type: ignore.
    ctor: Any = PMipError

    with pytest.raises(TypeError):
        ctor("positional details rejected", {"key": "value"})


# ==============================================================================
# GROUP 6: Integrity & Invariants
# Note: Verifies public exception surface and constructor signature parity.
# ==============================================================================


@pytest.mark.unit
@pytest.mark.integrity
def test_errors_module_interface_contract() -> None:
    """Verify p_mip.errors exposes exactly the expected public class contracts."""
    # Arrange
    public_error_classes = {
        name: obj
        for name, obj in inspect.getmembers(errors, inspect.isclass)
        if not name.startswith("_")
        and obj.__module__ == errors.__name__
        and issubclass(obj, PMipError)
    }

    # Assert exact class set (no missing or unexpected public subclasses).
    assert set(public_error_classes) == _EXPECTED_CLASS_NAMES

    for cls in public_error_classes.values():
        assert isinstance(cls.code, str)
        assert isinstance(cls.exit_code, int)
        sig = inspect.signature(cls.__init__)
        details_param = sig.parameters["details"]
        assert details_param.kind is inspect.Parameter.KEYWORD_ONLY
        assert details_param.default is None
