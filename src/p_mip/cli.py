"""Path: src/p_mip/cli.py

argparse dispatcher (`mip`) and exit-code routing.
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Sequence
from pathlib import Path

from p_mip import __version__
from p_mip.commands.config import run_config
from p_mip.config import DEFAULT_RUNTIME_CONFIG, load_runtime_config
from p_mip.errors import PMipError
from p_mip.output import emit_error, emit_success

_REPO_RE = re.compile(r"^[^/\s]+/[^/\s]+$")


def _validate_repo(value: str) -> str:
    if not _REPO_RE.match(value):
        raise argparse.ArgumentTypeError(
            f"Invalid repo '{value}'. Expected <owner/repo> format."
        )
    return value


def _check_rules(
    parser: argparse.ArgumentParser,
    rules: tuple[tuple[bool, str], ...],
) -> None:
    """Abort with argparse error on the first violated rule."""
    for invalid, message in rules:
        if invalid:
            parser.error(message)


def _get_pre_rules(args: argparse.Namespace) -> tuple[tuple[bool, str], ...]:
    """Return pre-implication validation rules for ``mip get``."""
    has_p = args.project is not None
    has_P = args.projects
    has_i = args.issue is not None
    has_I = args.issues
    has_s = args.sprint is not None
    has_r = args.repo is not None
    has_d = args.details

    return (
        (
            not any((has_p, has_P, has_i, has_I, has_s, has_r)),
            "At least one target selector (-p, -P, -i, -I, or -s) is required.",
        ),
        (
            has_P and any((has_p, has_i, has_I, has_s, has_r, has_d)),
            "-P/--projects cannot be combined with any other flag.",
        ),
        (has_p and has_i, "-p/--project cannot be combined with -i/--issue."),
        (has_i and has_I, "-i/--issue and -I/--issues are mutually exclusive."),
        (has_i and not has_r, "-i/--issue requires -r/--repo <owner/repo>."),
        (has_s and not has_p, "-s/--sprint requires -p/--project."),
        (
            has_s and (has_i or has_r),
            "-s/--sprint cannot be combined with -i/--issue or -r/--repo.",
        ),
    )


def _get_post_rules(args: argparse.Namespace) -> tuple[tuple[bool, str], ...]:
    """Return post-implication validation rules for ``mip get``."""
    has_p = args.project is not None
    has_i = args.issue is not None
    has_I = args.issues
    has_r = args.repo is not None

    return (
        (
            has_I and not (has_p or has_r),
            "-I/--issues requires either -p/--project or -r/--repo.",
        ),
        (
            has_I and has_p and has_r,
            "-p/--project and -r/--repo cannot be combined.",
        ),
        (
            has_r and not (has_i or has_I),
            "-r/--repo requires either -i/--issue or -I/--issues.",
        ),
        (has_p and has_r, "-p/--project and -r/--repo cannot be combined."),
    )


def _validate_get_args(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> None:
    """Validate ``mip get`` option combinations against the 7x7 matrix."""
    _check_rules(parser, _get_pre_rules(args))
    if args.sprint is not None:
        args.issues = True  # -s implies -I
    _check_rules(parser, _get_post_rules(args))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mip",
        description="Raw JSON data extraction CLI for GitHub projects, open issues, and branches.",
    )
    parser.add_argument(
        "-V", "--version", action="version", version=f"p-mip {__version__}"
    )
    parser.add_argument(
        "--config", metavar="PATH", help="Override P_MIP_CONFIG TOML file path."
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    get_parser = subparsers.add_parser(
        "get", help="Extract raw JSON for projects or open issues."
    )
    get_parser.add_argument(
        "-p", "--project", type=int, metavar="NUM", help="Target project number."
    )
    get_parser.add_argument(
        "-P", "--projects", action="store_true", help="List all projects."
    )
    get_parser.add_argument(
        "-i", "--issue", type=int, metavar="NUM", help="Target issue number."
    )
    get_parser.add_argument(
        "-I", "--issues", action="store_true", help="List open issues."
    )
    get_parser.add_argument(
        "-s", "--sprint", type=int, metavar="NUM", help="Filter open issues by sprint."
    )
    get_parser.add_argument(
        "-r",
        "--repo",
        type=_validate_repo,
        metavar="OWNER/REPO",
        help="Repository (<owner/repo>).",
    )
    get_parser.add_argument(
        "-d",
        "--details",
        action="store_true",
        help="Include full metadata/body content.",
    )

    branches_parser = subparsers.add_parser(
        "branches", help="List branches across linked repositories."
    )
    branches_parser.add_argument(
        "-p", "--project", type=int, metavar="NUM", help="Target project number."
    )
    branches_parser.add_argument(
        "-r",
        "--repo",
        type=_validate_repo,
        metavar="OWNER/REPO",
        help="Filter to one repository.",
    )

    config_parser = subparsers.add_parser(
        "config", help="Read-only environment and schema verification."
    )
    config_parser.add_argument(
        "-p",
        "--project",
        type=int,
        required=True,
        metavar="NUM",
        help="Target project number.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "get":
        _validate_get_args(parser, args)

    try:
        config_path = Path(args.config) if args.config else DEFAULT_RUNTIME_CONFIG
        if args.command == "config":
            return run_config(project_number=args.project, config_path=config_path)

        cfg = load_runtime_config(config_path)
        emit_success(
            command=args.command,
            owner=cfg.name,
            owner_type=cfg.type,
            args={
                k: v for k, v in vars(args).items() if k not in {"command", "config"}
            },
            data={"status": "not_implemented_yet"},
        )
        return 0
    except PMipError as exc:
        emit_error(command=args.command, error=exc)
        return exc.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
