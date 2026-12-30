"""Path: tests/test_cli.py

Unit, regression, and integration tests for ``p_mip.cli``.

Operational Role:
 Verifies the ``mip`` argparse entrypoint across:
 - Top-level flags (``-V``/``--version``, ``--config``, required subcommand).
 - ``_validate_repo`` format validation.
 - ``_validate_get_args`` pre-implication, ``-s`` -> ``-I`` implication, and
   post-implication validation rules (the 7x7 option matrix).
 - Subparser isolation (``mip branches`` accepting ``-d``/``--details`` and
   rejecting ``get``-only flags).
 - Command dispatch to ``run_config``, ``run_get``, and ``run_branches`` with
   exit-code propagation and ``PMipError`` envelope handling.
 - End-to-end integration confirming the legacy ``not_implemented_yet`` stub
   is gone and ``__main__`` executes cleanly.
"""

from __future__ import annotations

import argparse
import runpy
import sys
from typing import Any

import pytest

from p_mip import __version__ as PACKAGE_VERSION
from p_mip import cli
from p_mip.commands import branches as cmd_branches
from p_mip.config import DEFAULT_RUNTIME_CONFIG, OwnerConfig
from p_mip.errors import ConfigInvalidError

__version__ = "1.0.0+build.4"

# ------------------------------------------------------------------------------
# Module-Level Parameter Sets
# ------------------------------------------------------------------------------

VALID_GET_CASES = [
    pytest.param(["get", "-P"], {"projects": True, "issues": False}, id="TC-05_P"),
    pytest.param(["get", "-p", "5"], {"project": 5, "issues": False}, id="TC-06_p"),
    pytest.param(
        ["get", "-p", "5", "-d"],
        {"project": 5, "details": True, "issues": False},
        id="TC-07_p_d",
    ),
    pytest.param(
        ["get", "-p", "5", "-I"],
        {"project": 5, "issues": True, "details": False},
        id="TC-08_p_I",
    ),
    pytest.param(
        ["get", "-p", "5", "-I", "-d"],
        {"project": 5, "issues": True, "details": True},
        id="TC-09_p_I_d",
    ),
    pytest.param(
        ["get", "-p", "5", "-s", "1"],
        {"project": 5, "sprint": 1, "issues": True},
        id="TC-10_p_s_implies_I",
    ),
    pytest.param(
        ["get", "-p", "5", "-s", "1", "-I", "-d"],
        {"project": 5, "sprint": 1, "issues": True, "details": True},
        id="TC-11_p_s_I_d",
    ),
    pytest.param(
        ["get", "-r", "glnnlhmn/p-mip", "-I"],
        {"repo": "glnnlhmn/p-mip", "issues": True, "details": False},
        id="TC-12_r_I",
    ),
    pytest.param(
        ["get", "-r", "glnnlhmn/p-mip", "-I", "-d"],
        {"repo": "glnnlhmn/p-mip", "issues": True, "details": True},
        id="TC-13_r_I_d",
    ),
    pytest.param(
        ["get", "-r", "glnnlhmn/p-mip", "-i", "4"],
        {"repo": "glnnlhmn/p-mip", "issue": 4, "details": False},
        id="TC-14_r_i",
    ),
    pytest.param(
        ["get", "-r", "glnnlhmn/p-mip", "-i", "4", "-d"],
        {"repo": "glnnlhmn/p-mip", "issue": 4, "details": True},
        id="TC-15_r_i_d",
    ),
]

INVALID_GET_CASES = [
    pytest.param(["get"], id="TC-16_no_selectors"),
    pytest.param(["get", "-d"], id="TC-17_details_only"),
    pytest.param(["get", "-P", "-p", "5"], id="TC-18_P_with_p"),
    pytest.param(["get", "-P", "-i", "1"], id="TC-19_P_with_i"),
    pytest.param(["get", "-P", "-I"], id="TC-20_P_with_I"),
    pytest.param(["get", "-P", "-s", "1"], id="TC-21_P_with_s"),
    pytest.param(["get", "-P", "-r", "glnnlhmn/p-mip"], id="TC-22_P_with_r"),
    pytest.param(["get", "-P", "-d"], id="TC-23_P_with_d"),
    pytest.param(["get", "-p", "5", "-i", "1"], id="TC-24_p_with_i"),
    pytest.param(["get", "-r", "glnnlhmn/p-mip", "-i", "1", "-I"], id="TC-25_i_with_I"),
    pytest.param(["get", "-i", "1"], id="TC-26_i_without_r"),
    pytest.param(["get", "-s", "1"], id="TC-27_s_without_p"),
    pytest.param(["get", "-p", "5", "-s", "1", "-i", "1"], id="TC-28_s_with_i"),
    pytest.param(
        ["get", "-p", "5", "-s", "1", "-r", "glnnlhmn/p-mip"],
        id="TC-29_s_with_r",
    ),
    pytest.param(["get", "-I"], id="TC-30_I_without_target"),
    pytest.param(
        ["get", "-p", "5", "-r", "glnnlhmn/p-mip", "-I"],
        id="TC-31_I_with_p_and_r",
    ),
    pytest.param(["get", "-r", "glnnlhmn/p-mip"], id="TC-32_r_without_i_or_I"),
    pytest.param(["get", "-p", "5", "-r", "glnnlhmn/p-mip"], id="TC-33_p_with_r"),
]

VALID_REPO_STRINGS = [
    pytest.param("glnnlhmn/p-mip", id="TC-03_standard"),
    pytest.param("user1/repo_2.0", id="TC-03_digits_dot_underscore"),
]

INVALID_REPO_STRINGS = [
    pytest.param("", id="TC-04_empty"),
    pytest.param("p-mip", id="TC-04_no_slash"),
    pytest.param("/p-mip", id="TC-04_missing_owner"),
    pytest.param("glnnlhmn/", id="TC-04_missing_name"),
    pytest.param("a/b/c", id="TC-04_extra_slash"),
    pytest.param("glnn lhmn/p-mip", id="TC-04_whitespace"),
]


# ------------------------------------------------------------------------------
# GROUP 1: Parser Construction & Top-Level Flags
# Note: Subcommand registration, --version, --config, required subcommand.
# ------------------------------------------------------------------------------


@pytest.mark.smoke
@pytest.mark.unit
def test_build_parser_registers_subcommands_and_version(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify TC-01: parser registers get, branches, config and prints version."""
    parser = cli.build_parser()
    assert parser.prog == "mip"

    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["--version"])
    assert exc_info.value.code == 0
    assert f"p-mip {PACKAGE_VERSION}" in capsys.readouterr().out


@pytest.mark.unit
def test_parser_requires_subcommand_and_parses_config_override() -> None:
    """Verify TC-02: missing subcommand exits 2; --config is captured globally."""
    parser = cli.build_parser()

    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args([])
    assert exc_info.value.code == 2

    args = parser.parse_args(["--config", "custom.toml", "config", "-p", "5"])
    assert args.config == "custom.toml"
    assert args.command == "config"
    assert args.project == 5


# ------------------------------------------------------------------------------
# GROUP 2: _validate_repo & _validate_get_args (7x7 Matrix)
# Note: Direct validation of repo format and get option combinations.
# ------------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("repo", VALID_REPO_STRINGS)
def test_validate_repo_accepts_valid_owner_repo(repo: str) -> None:
    """Verify TC-03: valid owner/repo strings pass _validate_repo unchanged."""
    assert cli._validate_repo(repo) == repo


@pytest.mark.regression
@pytest.mark.parametrize("bad_repo", INVALID_REPO_STRINGS)
def test_validate_repo_rejects_invalid_strings(bad_repo: str) -> None:
    """Verify TC-04: malformed owner/repo strings raise ArgumentTypeError."""
    with pytest.raises(argparse.ArgumentTypeError, match="Invalid repo"):
        cli._validate_repo(bad_repo)


@pytest.mark.unit
@pytest.mark.parametrize(("argv", "expected"), VALID_GET_CASES)
def test_validate_get_args_accepts_valid_combinations(
    argv: list[str],
    expected: dict[str, Any],
) -> None:
    """Verify TC-05..TC-15: valid mip get combinations pass and -s implies -I."""
    parser = cli.build_parser()
    args = parser.parse_args(argv)
    cli._validate_get_args(parser, args)
    for key, value in expected.items():
        assert getattr(args, key) == value


@pytest.mark.regression
@pytest.mark.parametrize("argv", INVALID_GET_CASES)
def test_validate_get_args_rejects_invalid_combinations(argv: list[str]) -> None:
    """Verify TC-16..TC-33: invalid mip get combinations abort with exit code 2."""
    parser = cli.build_parser()
    args = parser.parse_args(argv)
    with pytest.raises(SystemExit) as exc_info:
        cli._validate_get_args(parser, args)
    assert exc_info.value.code == 2


# ------------------------------------------------------------------------------
# GROUP 3: Subparser Specifics (branches & config)
# Note: Config required -p, branches -p/-r/-d parsing, type checks.
# ------------------------------------------------------------------------------


@pytest.mark.unit
def test_config_subparser_requires_project_flag() -> None:
    """Verify TC-34: mip config without -p exits with code 2."""
    parser = cli.build_parser()
    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["config"])
    assert exc_info.value.code == 2


@pytest.mark.unit
@pytest.mark.parametrize(
    ("argv", "expected_p", "expected_r", "expected_d"),
    [
        pytest.param(["branches", "-p", "5"], 5, None, False, id="TC-35_branches_p"),
        pytest.param(
            ["branches", "-r", "glnnlhmn/p-mip"],
            None,
            "glnnlhmn/p-mip",
            False,
            id="TC-36_branches_r",
        ),
        pytest.param(
            ["branches", "-r", "glnnlhmn/p-mip", "-d"],
            None,
            "glnnlhmn/p-mip",
            True,
            id="TC-36b_branches_r_d",
        ),
        pytest.param(
            ["branches", "-p", "5", "--details"],
            5,
            None,
            True,
            id="TC-36c_branches_p_details",
        ),
    ],
)
def test_branches_subparser_accepts_project_or_repo(
    argv: list[str],
    expected_p: int | None,
    expected_r: str | None,
    expected_d: bool,
) -> None:
    """Verify TC-35/TC-36: branches parses -p, -r, and -d/--details."""
    args = cli.build_parser().parse_args(argv)
    assert args.command == "branches"
    assert args.project == expected_p
    assert args.repo == expected_r
    assert args.details is expected_d


@pytest.mark.regression
@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["get", "-p", "abc"], id="TC-37_get_non_int_p"),
        pytest.param(["get", "-r", "glnnlhmn/p-mip", "-i", "abc"], id="TC-38_get_non_int_i"),
        pytest.param(["branches", "-p", "abc"], id="TC-39_branches_non_int_p"),
        pytest.param(["config", "-p", "abc"], id="TC-40_config_non_int_p"),
    ],
)
def test_numeric_flags_reject_non_integer_values(argv: list[str]) -> None:
    """Verify TC-37..TC-40: argparse rejects non-integer values for -p and -i."""
    with pytest.raises(SystemExit) as exc_info:
        cli.build_parser().parse_args(argv)
    assert exc_info.value.code == 2


# ------------------------------------------------------------------------------
# GROUP 4: Command Dispatch, Error Routing & Integration (TC-41..TC-47)
# Note: Verifies main() routes config/get/branches to real handlers, rejects
#       get-only flags on branches, handles PMipError, drops the stub, and
#       runs cleanly via python -m p_mip.cli.
# ------------------------------------------------------------------------------


@pytest.mark.smoke
@pytest.mark.unit
@pytest.mark.parametrize("exit_code", [0, 1], ids=["exit_0", "exit_1"])
def test_main_dispatches_config_to_run_config(
    monkeypatch: pytest.MonkeyPatch,
    exit_code: int,
) -> None:
    """Verify TC-41: mip config -p 5 dispatches to run_config and propagates exit code."""
    captured: dict[str, Any] = {}

    def _fake_run_config(**kwargs: Any) -> int:
        captured.update(kwargs)
        return exit_code

    monkeypatch.setattr(cli, "run_config", _fake_run_config)

    code = cli.main(["config", "-p", "5"])

    assert code == exit_code
    assert captured["project_number"] == 5
    assert captured["config_path"] == DEFAULT_RUNTIME_CONFIG


@pytest.mark.smoke
@pytest.mark.unit
@pytest.mark.parametrize(
    ("argv", "expected_kwargs"),
    [
        pytest.param(
            ["get", "-P"],
            {"list_projects": True, "project_number": None},
            id="TC-42_get_projects",
        ),
        pytest.param(
            ["get", "-p", "5"],
            {"list_projects": False, "project_number": 5, "details": False},
            id="TC-42_get_project",
        ),
        pytest.param(
            ["get", "-p", "5", "-I", "-d"],
            {"project_number": 5, "list_issues": True, "details": True},
            id="TC-42_get_project_issues_details",
        ),
        pytest.param(
            ["get", "-p", "5", "-s", "1"],
            {"project_number": 5, "sprint": 1, "list_issues": True},
            id="TC-42_get_project_sprint",
        ),
        pytest.param(
            ["get", "-r", "glnnlhmn/p-mip", "-i", "4"],
            {"repo": "glnnlhmn/p-mip", "issue_number": 4},
            id="TC-42_get_repo_issue",
        ),
    ],
)
def test_main_dispatches_get_to_run_get(
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    expected_kwargs: dict[str, Any],
) -> None:
    """Verify TC-42: mip get modes dispatch to run_get with parsed kwargs."""
    captured: dict[str, Any] = {}

    def _fake_run_get(**kwargs: Any) -> int:
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(cli, "run_get", _fake_run_get)

    code = cli.main(argv)

    assert code == 0
    for key, value in expected_kwargs.items():
        assert captured[key] == value


@pytest.mark.smoke
@pytest.mark.unit
@pytest.mark.parametrize(
    ("argv", "expected_kwargs"),
    [
        pytest.param(
            ["branches", "-p", "5"],
            {"project_number": 5, "repo": None, "details": False},
            id="TC-43_branches_project",
        ),
        pytest.param(
            ["branches", "-r", "glnnlhmn/p-mip"],
            {"project_number": None, "repo": "glnnlhmn/p-mip", "details": False},
            id="TC-43_branches_repo",
        ),
        pytest.param(
            ["branches", "-r", "glnnlhmn/p-mip", "-d"],
            {"project_number": None, "repo": "glnnlhmn/p-mip", "details": True},
            id="TC-43b_branches_repo_details",
        ),
    ],
)
def test_main_dispatches_branches_to_run_branches(
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    expected_kwargs: dict[str, Any],
) -> None:
    """Verify TC-43: mip branches modes dispatch to run_branches with parsed kwargs."""
    captured: dict[str, Any] = {}

    def _fake_run_branches(**kwargs: Any) -> int:
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(cli, "run_branches", _fake_run_branches)

    code = cli.main(argv)

    assert code == 0
    for key, value in expected_kwargs.items():
        assert captured[key] == value


@pytest.mark.regression
@pytest.mark.parametrize(
    "extra_flag",
    ["-s", "-i", "-P", "-I"],
    ids=[
        "TC-44_reject_s",
        "TC-44_reject_i",
        "TC-44_reject_P",
        "TC-44_reject_I",
    ],
)
def test_branches_rejects_get_only_flags(extra_flag: str) -> None:
    """Verify TC-44: mip branches rejects mip get flags via argparse (exit code 2)."""
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["branches", "-p", "5", extra_flag])
    assert exc_info.value.code == 2


@pytest.mark.integration
def test_main_no_longer_returns_not_implemented_stub(
    monkeypatch: pytest.MonkeyPatch,
    sample_owner: OwnerConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify TC-45: main() emits plain-text branches instead of not_implemented_yet."""
    monkeypatch.setattr(cmd_branches, "load_runtime_config", lambda _p: sample_owner)
    monkeypatch.setattr(
        cmd_branches,
        "run_gh_json",
        lambda args: [{"name": "main"}, {"name": "beacon"}] if args[0] == "api" else [],
    )

    code = cli.main(["branches", "-r", "glnnlhmn/p-mip"])

    assert code == 0
    raw = capsys.readouterr().out
    assert "not_implemented_yet" not in raw
    assert raw == "beacon\nmain\n"


@pytest.mark.regression
def test_main_emits_error_envelope_on_pmip_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify TC-46: PMipError inside main() emits stderr error envelope and exit_code."""

    def _boom(_args: argparse.Namespace, _cfg_path: Any) -> int:
        raise ConfigInvalidError("bad dispatch config")

    monkeypatch.setattr(cli, "_dispatch_command", _boom)

    code = cli.main(["config", "-p", "5"])

    assert code == 1
    err = capsys.readouterr().err
    assert "CONFIG_INVALID" in err
    assert "bad dispatch config" in err


@pytest.mark.unit
def test_dunder_main_executes_cli_main_via_runpy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify TC-47: running p_mip.cli as __main__ invokes main() and exits 0."""
    monkeypatch.setattr(sys, "argv", ["mip", "--version"])
    monkeypatch.delitem(sys.modules, "p_mip.cli", raising=False)

    with pytest.raises(SystemExit) as exc_info:
        runpy.run_module("p_mip.cli", run_name="__main__")

    assert exc_info.value.code == 0
