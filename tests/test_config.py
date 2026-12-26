"""Path: tests/test_config.py

Test suite for p_mip.config covering runtime config, owner precedence, and
static schema validation (TC-01..TC-38), plus crisp.toml pre-push hook
configuration regression check.

Operational Role:
 Exercises p_mip.config across Normal, Edge, and Rare scenarios using
 module-level parametrized tables and shared tmp_path fixtures from
 tests/conftest.py. Enforces owner precedence (CLI > Env > p_mip.toml >
 pyproject.toml), schema field/workflow/label/view contracts, defensive
 type/section guards, CRLF compatibility, ConfigError handling, and
 dataclass immutability.
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

from p_mip.config import (
    ConfigError,
    load_runtime_config,
    load_schema,
    resolve_owner,
)

__version__ = "1.0.0+build.4"

# ------------------------------------------------------------------------------
# Module-level parameter sets (1:1 mapped to Config Test Review sheet)
# ------------------------------------------------------------------------------

OWNER_PRECEDENCE_CASES = [
    pytest.param(
        {"owner": "cli-user", "owner_type": "org"},
        {"GH_PROJECT_OWNER": "env-user", "GH_PROJECT_OWNER_TYPE": "user"},
        True,
        True,
        ("cli-user", "org"),
        id="TC-01_cli_flag_overrides_all",
    ),
    pytest.param(
        {"owner": None, "owner_type": None},
        {"GH_PROJECT_OWNER": "env-user", "GH_PROJECT_OWNER_TYPE": "org"},
        True,
        True,
        ("env-user", "org"),
        id="TC-02_env_overrides_files",
    ),
    pytest.param(
        {"owner": None, "owner_type": None},
        {},
        True,
        True,
        ("glnnlhmn", "user"),
        id="TC-03_p_mip_toml_overrides_pyproject",
    ),
    pytest.param(
        {"owner": None, "owner_type": None},
        {},
        False,
        True,
        ("glnnlhmn", "user"),
        id="TC-04_falls_back_to_pyproject",
    ),
]

OWNER_EDGE_CASES = [
    pytest.param(
        {"owner": "cli-user", "owner_type": None},
        {"GH_PROJECT_OWNER_TYPE": "org"},
        True,
        ("cli-user", "org"),
        None,
        id="TC-11_partial_override_cli_and_env",
    ),
    pytest.param(
        {"owner": None, "owner_type": None},
        {"GH_PROJECT_OWNER": " "},
        True,
        ("glnnlhmn", "user"),
        None,
        id="TC-12_empty_env_var_ignored",
    ),
    pytest.param(
        {"owner": "glnnlhmn", "owner_type": "team"},
        {},
        False,
        None,
        ConfigError,
        id="TC-13_invalid_owner_type_rejected",
    ),
]

FIELD_VALIDATION_CASES = [
    pytest.param(
        'Priority = { type = "single_select" }',
        id="TC-16_single_select_missing_options",
    ),
    pytest.param(
        'Iteration = { type = "iteration" }',
        id="TC-17_unsupported_field_type_rejected",
    ),
]

SCHEMA_ERROR_CASES = [
    pytest.param(
        '[project]\nauto_add = "unterminated\n',
        False,
        id="TC-22_malformed_toml_syntax",
    ),
    pytest.param(
        "[project]\nauto_add = true\nissue_status_sync = true\n\n"
        "[project.workflows]\nauto_close_issue = true\n",
        False,
        id="TC-26_missing_required_fields_section",
    ),
    pytest.param(
        "[project]\nauto_add = true\nissue_status_sync = true\n\n"
        '[project.fields]\nStatus = { type = "text" }\n\n'
        "[project.workflows]\nauto_close_issue = true\n\n"
        '[repo.labels]\nbug = { color = "D73A4A", required = true, description = "Bug" }\n',
        True,
        id="TC-23_crlf_line_endings_supported",
    ),
]

RUNTIME_ERROR_CASES = [
    pytest.param(
        '[other]\nname = "glnnlhmn"\n',
        id="TC-27_missing_owner_section",
    ),
    pytest.param(
        '[owner]\nname = " "\ntype = "user"\n',
        id="TC-28_blank_owner_name",
    ),
]

SCHEMA_GUARD_CASES = [
    pytest.param(
        "[other]\nauto_add = true\n",
        id="TC-29_missing_project_section",
    ),
    pytest.param(
        '[project]\nauto_add = true\n[project.fields]\nStatus = "not_a_table"\n',
        id="TC-30_field_not_a_table",
    ),
    pytest.param(
        '[project]\nauto_add = true\n[project.fields]\nStatus = { type = "text" }\n',
        id="TC-31_missing_workflows_section",
    ),
    pytest.param(
        '[project]\nauto_add = true\n[project.fields]\nStatus = { type = "text" }\n'
        '[project.workflows]\nauto_close_issue = "yes"\n',
        id="TC-32_workflow_invalid_type",
    ),
    pytest.param(
        '[project]\nauto_add = true\n[project.fields]\nStatus = { type = "text" }\n'
        "[project.workflows]\nauto_close_issue = true\n[repo.labels]\n",
        id="TC-33_empty_labels_section",
    ),
    pytest.param(
        '[project]\nauto_add = true\n[project.fields]\nStatus = { type = "text" }\n'
        '[project.workflows]\nauto_close_issue = true\n[repo.labels]\nbug = "red"\n',
        id="TC-34_label_not_a_table",
    ),
    pytest.param(
        '[project]\nauto_add = true\n[project.fields]\nStatus = { type = "text" }\n'
        "[project.workflows]\nauto_close_issue = true\n"
        '[repo.labels]\nbug = { color = "D73A4A", required = "yes" }\n',
        id="TC-35_label_required_not_bool",
    ),
    pytest.param(
        '[project]\nauto_add = true\nviews = "not_a_table"\n'
        '[project.fields]\nStatus = { type = "text" }\n'
        "[project.workflows]\nauto_close_issue = true\n"
        '[repo.labels]\nbug = { color = "D73A4A", required = true }\n',
        id="TC-36_views_not_a_table",
    ),
    pytest.param(
        '[project]\nauto_add = true\n[project.fields]\nStatus = { type = "text" }\n'
        "[project.workflows]\nauto_close_issue = true\n"
        '[project.views]\nactive_sprint = "not_a_table"\n'
        '[repo.labels]\nbug = { color = "D73A4A", required = true }\n',
        id="TC-37_view_entry_not_a_table",
    ),
]


# ==========================================================================
# GROUP 3: Edge Cases & Boundary Conditions
# Note: Partial overrides, blank env vars, optional views, and CRLF inputs.
# ==========================================================================


@pytest.mark.regression
@pytest.mark.parametrize(
    ("cli_kwargs", "env_vars", "use_runtime", "expected", "raises_exc"),
    OWNER_EDGE_CASES,
)
def test_resolve_owner_edge_cases_handled(
    cli_kwargs: dict[str, Any],
    env_vars: dict[str, str],
    use_runtime: bool,
    expected: tuple[str, str] | None,
    raises_exc: type[Exception] | None,
    clean_env: None,
    monkeypatch: pytest.MonkeyPatch,
    valid_owner_toml: Path,
    mock_cli_args: Callable[..., dict[str, Any]],
) -> None:
    """Verify partial overrides, blank env vars, and invalid owner types."""
    # Arrange
    for key, value in env_vars.items():
        monkeypatch.setenv(key, value)
    args = mock_cli_args(**cli_kwargs)
    runtime_path = (
        valid_owner_toml if use_runtime else valid_owner_toml.parent / "missing.toml"
    )

    # Act / Assert
    if raises_exc is not None:
        with pytest.raises(raises_exc):
            resolve_owner(
                cli_owner=args["owner"],
                cli_owner_type=args["owner_type"],
                config_path=runtime_path,
            )
    else:
        owner = resolve_owner(
            cli_owner=args["owner"],
            cli_owner_type=args["owner_type"],
            config_path=runtime_path,
        )
        assert (owner.name, owner.type) == expected


# ==========================================================================
# GROUP 4: Error Handling & Validation Failures
# Note: Missing files, malformed TOML, invalid fields/workflows/labels, and
# defensive structural type guards.
# ==========================================================================


@pytest.mark.regression
@pytest.mark.parametrize("field_line", FIELD_VALIDATION_CASES)
def test_load_schema_invalid_field_raises_config_error(
    field_line: str,
    write_toml: Callable[[str, str], Path],
) -> None:
    """Verify invalid field definitions raise ConfigError."""
    content = (
        "[project]\nauto_add = true\nissue_status_sync = true\n\n"
        f"[project.fields]\n{field_line}\n\n"
        "[project.workflows]\nauto_close_issue = true\n\n"
        '[repo.labels]\nbug = { color = "D73A4A", required = true, description = "Bug" }\n'
    )
    schema_path = write_toml("invalid_field.schema.toml", content)
    with pytest.raises(ConfigError):
        load_schema(schema_path)


@pytest.mark.regression
@pytest.mark.parametrize(("content", "should_succeed"), SCHEMA_ERROR_CASES)
def test_load_schema_error_and_crlf_cases_handled(
    content: str,
    should_succeed: bool,
    tmp_path: Path,
) -> None:
    """Verify malformed TOML, missing sections, and CRLF line endings."""
    schema_path = tmp_path / "case.schema.toml"
    raw = content.replace("\n", "\r\n") if should_succeed else content
    schema_path.write_bytes(raw.encode("utf-8"))

    if should_succeed:
        schema = load_schema(schema_path)
        assert "Status" in schema.fields
    else:
        with pytest.raises(ConfigError):
            load_schema(schema_path)


@pytest.mark.regression
@pytest.mark.parametrize("content", RUNTIME_ERROR_CASES)
def test_load_runtime_config_invalid_owner_raises_config_error(
    content: str,
    write_toml: Callable[[str, str], Path],
) -> None:
    """Verify missing or blank [owner] entries raise ConfigError."""
    cfg_path = write_toml("bad_owner.toml", content)
    with pytest.raises(ConfigError):
        load_runtime_config(cfg_path)


@pytest.mark.regression
@pytest.mark.parametrize("content", SCHEMA_GUARD_CASES)
def test_load_schema_defensive_guards_raise_config_error(
    content: str,
    write_toml: Callable[[str, str], Path],
) -> None:
    """Verify structural type and missing-section guards raise ConfigError."""
    schema_path = write_toml("guard.schema.toml", content)
    with pytest.raises(ConfigError):
        load_schema(schema_path)


@pytest.mark.regression
def test_resolve_owner_non_dict_section_returns_fallback_error(
    clean_env: None,
    write_toml: Callable[[str, str], Path],
) -> None:
    """Verify non-table owner sections are ignored safely during resolution."""
    bad_runtime = write_toml("config/bad_p_mip.toml", 'owner = "not_a_table"\n')
    bad_pyproject = write_toml("bad_pyproject.toml", 'tool = "not_a_table"\n')
    with pytest.raises(ConfigError):
        resolve_owner(config_path=bad_runtime, pyproject_path=bad_pyproject)


@pytest.mark.regression
def test_load_schema_missing_file_raises_config_error(tmp_path: Path) -> None:
    """Verify missing schema file raises ConfigError mentioning the path."""
    missing = tmp_path / "missing.schema.toml"
    with pytest.raises(ConfigError, match="missing.schema.toml"):
        load_schema(missing)


@pytest.mark.regression
def test_load_schema_workflow_missing_enabled_raises_config_error(
    write_toml: Callable[[str, str], Path],
) -> None:
    """Verify inline workflow table missing 'enabled' raises ConfigError."""
    content = (
        "[project]\nauto_add = true\nissue_status_sync = true\n\n"
        '[project.fields]\nStatus = { type = "text" }\n\n'
        '[project.workflows]\nauto_add_to_project = { filter = "is:issue" }\n\n'
        '[repo.labels]\nbug = { color = "D73A4A", required = true, description = "Bug" }\n'
    )
    schema_path = write_toml("bad_workflow.schema.toml", content)
    with pytest.raises(ConfigError):
        load_schema(schema_path)


@pytest.mark.regression
def test_resolve_owner_no_source_raises_config_error(
    clean_env: None,
    tmp_path: Path,
) -> None:
    """Verify missing all owner sources raises ConfigError."""
    with pytest.raises(ConfigError):
        resolve_owner(
            config_path=tmp_path / "missing.toml",
            pyproject_path=tmp_path / "missing_pyproject.toml",
        )


@pytest.mark.regression
def test_load_schema_invalid_hex_color_raises_config_error(
    write_toml: Callable[[str, str], Path],
) -> None:
    """Verify invalid 6-char hex label color raises ConfigError."""
    content = (
        "[project]\nauto_add = true\nissue_status_sync = true\n\n"
        '[project.fields]\nStatus = { type = "text" }\n\n'
        "[project.workflows]\nauto_close_issue = true\n\n"
        '[repo.labels]\nbug = { color = "GGG111", required = true, description = "Bad" }\n'
    )
    schema_path = write_toml("bad_color.schema.toml", content)
    with pytest.raises(ConfigError):
        load_schema(schema_path)


# ==========================================================================
# GROUP 5: Filesystem, CLI & Integration
# Note: TOML loading, precedence resolution, and schema parsing via tmp_path.
# ==========================================================================


@pytest.mark.integration
@pytest.mark.parametrize(
    ("cli_kwargs", "env_vars", "use_runtime", "use_pyproject", "expected"),
    OWNER_PRECEDENCE_CASES,
)
def test_resolve_owner_precedence_returns_expected_owner(
    cli_kwargs: dict[str, Any],
    env_vars: dict[str, str],
    use_runtime: bool,
    use_pyproject: bool,
    expected: tuple[str, str],
    clean_env: None,
    monkeypatch: pytest.MonkeyPatch,
    valid_owner_toml: Path,
    valid_pyproject_toml: Path,
    mock_cli_args: Callable[..., dict[str, Any]],
) -> None:
    """Verify CLI > Env > p_mip.toml > pyproject.toml owner precedence."""
    # Arrange
    for key, value in env_vars.items():
        monkeypatch.setenv(key, value)
    args = mock_cli_args(**cli_kwargs)
    runtime_path = (
        valid_owner_toml if use_runtime else valid_owner_toml.parent / "missing.toml"
    )
    pyproject_path = (
        valid_pyproject_toml
        if use_pyproject
        else valid_pyproject_toml.parent / "missing_pyproject.toml"
    )

    # Act
    owner = resolve_owner(
        cli_owner=args["owner"],
        cli_owner_type=args["owner_type"],
        config_path=runtime_path,
        pyproject_path=pyproject_path,
    )

    # Assert
    assert (owner.name, owner.type) == expected


@pytest.mark.smoke
@pytest.mark.integration
def test_load_runtime_config_valid_toml_returns_owner_config(
    valid_owner_toml: Path,
) -> None:
    """Verify valid config/p_mip.toml returns expected OwnerConfig."""
    cfg = load_runtime_config(valid_owner_toml)
    assert cfg.name == "glnnlhmn"
    assert cfg.type == "user"


@pytest.mark.smoke
@pytest.mark.integration
def test_load_schema_valid_toml_parses_all_sections(
    valid_schema_toml: Path,
) -> None:
    """Verify full config/p_mip.schema.toml parses all sections cleanly."""
    schema = load_schema(valid_schema_toml)
    assert schema.auto_add is True
    assert schema.issue_status_sync is True
    assert len(schema.fields) == 7
    assert len(schema.views) == 3
    assert len(schema.labels) == 5


@pytest.mark.integration
def test_load_schema_fields_accepts_all_supported_types(
    valid_schema_toml: Path,
) -> None:
    """Verify single_select, text, number, and date fields are all accepted."""
    schema = load_schema(valid_schema_toml)
    types = {field.type for field in schema.fields.values()}
    assert types == {"single_select", "text", "number", "date"}


@pytest.mark.integration
def test_load_schema_workflows_supports_bool_and_inline_table(
    valid_schema_toml: Path,
) -> None:
    """Verify plain bool and inline table workflows both parse cleanly."""
    schema = load_schema(valid_schema_toml)
    assert schema.workflows["auto_close_issue"] is True
    assert schema.workflows["auto_add_to_project"]["enabled"] is True


@pytest.mark.integration
def test_load_schema_views_parses_reference_suggestions(
    valid_schema_toml: Path,
) -> None:
    """Verify project views parse as suggestion-only reference fields."""
    schema = load_schema(valid_schema_toml)
    assert "active_sprint" in schema.views
    assert "full_backlog" in schema.views
    assert "milestones" in schema.views


@pytest.mark.integration
def test_load_schema_labels_preserves_minimum_set(
    valid_schema_toml: Path,
) -> None:
    """Verify repo labels parse with required flags preserved."""
    schema = load_schema(valid_schema_toml)
    assert schema.labels["bug"].required is True
    assert schema.labels["wontfix"].required is False


@pytest.mark.integration
def test_resolve_owner_missing_runtime_toml_uses_fallback(
    clean_env: None,
    tmp_path: Path,
    valid_pyproject_toml: Path,
) -> None:
    """Verify missing p_mip.toml falls back to pyproject.toml cleanly."""
    missing = tmp_path / "does_not_exist.toml"
    owner = resolve_owner(config_path=missing, pyproject_path=valid_pyproject_toml)
    assert owner.name == "glnnlhmn"


@pytest.mark.integration
def test_load_schema_without_views_loads_cleanly(
    minimal_schema_toml: Path,
) -> None:
    """Verify schema omitting optional [project.views] loads cleanly."""
    schema = load_schema(minimal_schema_toml)
    assert len(schema.views) == 0


@pytest.mark.integration
def test_load_schema_wontfix_label_preserves_optional_flag(
    valid_schema_toml: Path,
) -> None:
    """Verify wontfix label keeps required=False."""
    schema = load_schema(valid_schema_toml)
    assert schema.labels["wontfix"].required is False


# ==========================================================================
# GROUP 6: Integrity & Invariants
# Note: Immutability guarantees on loaded configuration dataclasses and
# repository hook configuration invariants.
# ==========================================================================


@pytest.mark.integrity
def test_load_runtime_config_dataclass_is_immutable(
    valid_owner_toml: Path,
) -> None:
    """Verify loaded config dataclasses reject attribute mutation."""
    cfg = load_runtime_config(valid_owner_toml)
    with pytest.raises(FrozenInstanceError):
        cfg.name = "mutated"  # type: ignore[misc]


@pytest.mark.integrity
@pytest.mark.regression
def test_crisp_toml_configures_pre_push_hooks_and_smoke_marker() -> None:
    """Verify crisp.toml defines pre_push test/radon gates and smoke_marker."""
    repo_root = Path(__file__).resolve().parent.parent
    crisp_path = repo_root / "crisp.toml"
    cfg = tomllib.loads(crisp_path.read_text(encoding="utf-8"))

    hooks = cfg.get("hooks", {})
    quality = cfg.get("quality", {})

    assert hooks.get("pre_push") == ["branch_guard", "pytest_cov", "radon_cc"]
    assert quality.get("smoke_marker") == "smoke"
    assert quality.get("radon_max_grade") == "C"
