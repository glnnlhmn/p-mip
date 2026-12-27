"""Path: tests/conftest.py

Root pytest configuration and shared fixtures for the p-mip test suite.

Operational Role:
 Provides universal, filesystem-isolated fixtures (synthetic TOML payload
 writers, valid runtime and schema config files, minimal schema variants,
 environment variable isolation, mock CLI argument factories, read-only guard
 constants, shared JSON/stream helpers, and offline ``gh`` subprocess runner
 and project/issue inspection fixtures) so every test module in tests/ can run
 deterministically without touching live repository configs or shell state.
"""

from __future__ import annotations

import io
import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from p_mip.config import OwnerConfig

__version__ = "1.0.0+build.6"

# ------------------------------------------------------------------------------
# Read-only guard constants
# ------------------------------------------------------------------------------

FIXTURES_DIR = Path(__file__).parent / "fixtures"

MUTATING_GH_TOKENS = frozenset(
    {"create", "edit", "delete", "add", "remove", "close", "reopen"}
)

# ------------------------------------------------------------------------------
# Synthetic TOML payloads
# ------------------------------------------------------------------------------

VALID_OWNER_TOML = """\
[owner]
name = "glnnlhmn"
type = "user"
"""

VALID_PYPROJECT_TOML = """\
[project]
name = "p-mip"

[tool.p_mip]
owner_name = "glnnlhmn"
owner_type = "user"
"""

VALID_SCHEMA_TOML = """\
[project]
auto_add = true
issue_status_sync = true

[project.fields]
"Actual (hrs)" = { type = "number" }
"LOE (hrs)" = { type = "number" }
Priority = { type = "single_select", options = ["High", "Medium", "Low"] }
Sequence = { type = "number" }
Sprint = { type = "text" }
Status = { type = "single_select", options = ["Backlog", "Todo", "In Progress", "Done"] }
"Target Date" = { type = "date" }

[project.workflows]
auto_add_sub_issues = false
auto_add_to_project = { enabled = true, filter = "is:issue is:open" }
auto_archive_items = false
auto_close_issue = true
code_changes_requested = false
code_review_approved = false
item_added_to_project = true
item_closed = true
item_reopened = true
pr_linked_to_issue = true
pr_merged = true
sync_with_issue_status = true

[project.views.active_sprint]
filter = "-status:Backlog -sprint::3"
group_by = []
layout = "BOARD_LAYOUT"
name = "Active Sprint"
sort_by = ["Sequence:ASC"]
visible_fields = ["Title", "Assignees", "Status", "Labels", "Sprint", "Sequence", "LOE (hrs)", "Target Date", "Priority"]

[project.views.full_backlog]
filter = "-status:Done"
group_by = []
layout = "TABLE_LAYOUT"
name = "Full Backlog"
sort_by = ["Sprint:ASC", "Sequence:ASC"]
visible_fields = ["Title", "Assignees", "Status", "Labels", "Sprint", "Sequence", "LOE (hrs)", "Target Date", "Priority"]

[project.views.milestones]
filter = ""
group_by = ["Sprint"]
layout = "ROADMAP_LAYOUT"
name = "Milestones"
sort_by = ["Sprint:ASC", "Sequence:ASC"]
visible_fields = ["Title", "Assignees", "Status", "Labels", "Sprint", "Sequence", "LOE (hrs)", "Target Date", "Priority"]

[repo.labels]
bug = { color = "D73A4A", required = true, description = "Something isn't working" }
documentation = { color = "1D76DB", required = true, description = "Improvements or additions to documentation" }
enhancement = { color = "BFDADC", required = true, description = "New feature or request" }
wontfix = { color = "ffffff", required = false, description = "This will not be worked on" }
blocked = { color = "b60205", required = true, description = "Blocked by dependency or external constraint" }
"""

MINIMAL_SCHEMA_TOML = """\
[project]
auto_add = true
issue_status_sync = true

[project.fields]
Status = { type = "single_select", options = ["Backlog", "Todo", "In Progress", "Done"] }

[project.workflows]
auto_add_to_project = { enabled = true, filter = "is:issue is:open" }

[repo.labels]
bug = { color = "D73A4A", required = true, description = "Something isn't working" }
"""


# ------------------------------------------------------------------------------
# Shared helpers
# ------------------------------------------------------------------------------


def load_json_fixture(filename: str) -> dict[str, Any]:
    """Load a canned JSON fixture from ``tests/fixtures/`` as a fresh dict."""
    raw = (FIXTURES_DIR / filename).read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(raw)
    data.pop("_path", None)
    return data


def parse_json_stream(stream: io.StringIO) -> dict[str, Any]:
    """Parse the single JSON envelope written to an in-memory stream."""
    raw = stream.getvalue()
    assert raw.strip() != ""
    payload: dict[str, Any] = json.loads(raw)
    return payload


def _make_completed_process(
    args: list[str],
    stdout: str = "",
    stderr: str = "",
    returncode: int = 0,
) -> subprocess.CompletedProcess[str]:
    """Build a synthetic CompletedProcess result for mocked gh calls."""
    return subprocess.CompletedProcess(
        args=args,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


# ------------------------------------------------------------------------------
# Shared pytest fixtures
# ------------------------------------------------------------------------------


@pytest.fixture
def sample_owner() -> OwnerConfig:
    """Return a deterministic OwnerConfig for offline command tests."""
    return OwnerConfig(name="glnnlhmn", type="user")


@pytest.fixture
def sample_project_view() -> dict[str, Any]:
    """Return a sample GitHub Projects v2 view payload."""
    return {
        "number": 5,
        "title": "p-mip: First Light",
        "shortDescription": "Core CLI build",
        "url": "https://github.com/users/glnnlhmn/projects/5",
        "readme": "# Project README",
        "closed": False,
    }


@pytest.fixture
def sample_project_fields_list() -> list[dict[str, Any]]:
    """Return mixed custom field definitions for project inspection tests."""
    return [
        {
            "name": "Status",
            "type": "ProjectV2SingleSelectField",
            "options": [{"name": "Todo"}],
        },
        {"name": "Sprint", "type": "ProjectV2Field"},
        {"name": "Target Date", "type": "ProjectV2Field"},
        {"name": "Notes", "type": "ProjectV2Field"},
    ]


@pytest.fixture
def sample_multi_repo_project_items() -> list[dict[str, Any]]:
    """Return sample project items spanning multiple repos, sprints, and states."""
    return [
        {
            "status": "Todo",
            "sprint": 1,
            "labels": ["enhancement", "blocked"],
            "assignees": ["glnnlhmn"],
            "milestone": {"title": "First Light"},
            "content": {
                "repository": "glnnlhmn/p-mip",
                "number": 4,
                "title": "Query open issues",
                "state": "OPEN",
                "body": "Implement -I, -s, -i, -r.",
                "comments": [{"author": "glnnlhmn", "body": "Scope locked."}],
            },
        },
        {
            "status": "Done",
            "sprint": 1,
            "labels": ["enhancement"],
            "assignees": [],
            "milestone": {"title": "First Light"},
            "content": {
                "repository": "glnnlhmn/crisp-ci",
                "number": 12,
                "title": "Add pre-push gate",
                "state": "CLOSED",
                "body": "Merged via PR.",
                "comments": [],
            },
        },
        {
            "status": "Backlog",
            "sprint": 2,
            "labels": ["bug"],
            "assignees": [],
            "milestone": None,
            "content": {
                "repository": "glnnlhmn/p-mip",
                "number": 9,
                "title": "Update docs",
                "state": "OPEN",
                "body": "Sync README with live CLI.",
                "comments": [],
            },
        },
    ]


@pytest.fixture
def write_toml(tmp_path: Path) -> Callable[[str, str], Path]:
    """Return a factory that writes synthetic TOML text inside tmp_path."""

    def _writer(filename: str, content: str) -> Path:
        target = tmp_path / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    return _writer


@pytest.fixture
def valid_owner_toml(write_toml: Callable[[str, str], Path]) -> Path:
    """Create a valid temporary config/p_mip.toml file."""
    return write_toml("config/p_mip.toml", VALID_OWNER_TOML)


@pytest.fixture
def valid_pyproject_toml(write_toml: Callable[[str, str], Path]) -> Path:
    """Create a valid temporary pyproject.toml with [tool.p_mip] fallback."""
    return write_toml("pyproject.toml", VALID_PYPROJECT_TOML)


@pytest.fixture
def valid_schema_toml(write_toml: Callable[[str, str], Path]) -> Path:
    """Create a valid temporary config/p_mip.schema.toml file."""
    return write_toml("config/p_mip.schema.toml", VALID_SCHEMA_TOML)


@pytest.fixture
def minimal_schema_toml(write_toml: Callable[[str, str], Path]) -> Path:
    """Create a minimal valid schema TOML omitting optional [project.views]."""
    return write_toml("config/minimal.schema.toml", MINIMAL_SCHEMA_TOML)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear p-mip owner environment variables before each test."""
    monkeypatch.delenv("GH_PROJECT_OWNER", raising=False)
    monkeypatch.delenv("GH_PROJECT_OWNER_TYPE", raising=False)


@pytest.fixture
def mock_cli_args() -> Callable[..., dict[str, Any]]:
    """Return a factory for minimal parsed CLI arguments."""

    def _factory(
        owner: str | None = None,
        owner_type: str | None = None,
        config: Path | None = None,
        schema: Path | None = None,
    ) -> dict[str, Any]:
        return {
            "owner": owner,
            "owner_type": owner_type,
            "config": config,
            "schema": schema,
        }

    return _factory


@pytest.fixture
def make_gh_runner() -> Callable[..., Callable[..., subprocess.CompletedProcess[str]]]:
    """Return a factory creating deterministic offline subprocess.run stubs for gh."""

    def _factory(
        *,
        auth_scopes: str = "project, repo",
        auth_returncode: int = 0,
        owner_login_type: str = "user",
        project_payload: dict[str, Any] | None = None,
        fields_payload: dict[str, Any] | None = None,
        items_payload: dict[str, Any] | None = None,
        labels_by_repo: dict[str, list[str]] | None = None,
        recorded_cmds: list[list[str]] | None = None,
    ) -> Callable[..., subprocess.CompletedProcess[str]]:
        active_project = (
            load_json_fixture("project_view.json")
            if project_payload is None
            else project_payload
        )
        active_fields = (
            load_json_fixture("project_fields.json")
            if fields_payload is None
            else fields_payload
        )
        active_items = (
            load_json_fixture("project_items.json")
            if items_payload is None
            else items_payload
        )
        active_labels = (
            {
                "glnnlhmn/p-mip": ["blocked", "bug", "documentation", "enhancement"],
                "glnnlhmn/crisp-ci": ["blocked", "bug", "documentation", "enhancement"],
            }
            if labels_by_repo is None
            else labels_by_repo
        )

        def _runner(
            cmd: list[str],
            **_kwargs: Any,
        ) -> subprocess.CompletedProcess[str]:
            if recorded_cmds is not None:
                recorded_cmds.append(list(cmd))

            if cmd[:2] == ["gh", "--version"]:
                return _make_completed_process(cmd, stdout="gh version 2.60.0\n")

            if cmd[:3] == ["gh", "auth", "status"]:
                if auth_returncode != 0:
                    return _make_completed_process(
                        cmd,
                        stderr="You are not logged into any GitHub hosts.",
                        returncode=1,
                    )
                return _make_completed_process(
                    cmd,
                    stdout=(
                        f"Logged in to github.com as glnnlhmn\n"
                        f"Token scopes: {auth_scopes}\n"
                    ),
                )

            if cmd[:2] == ["gh", "api"] and any("users/" in part for part in cmd):
                api_type = "Organization" if owner_login_type == "org" else "User"
                return _make_completed_process(
                    cmd, stdout=json.dumps({"login": "glnnlhmn", "type": api_type})
                )

            if cmd[:3] == ["gh", "project", "view"]:
                return _make_completed_process(cmd, stdout=json.dumps(active_project))

            if cmd[:3] == ["gh", "project", "field-list"]:
                return _make_completed_process(cmd, stdout=json.dumps(active_fields))

            if cmd[:3] == ["gh", "project", "item-list"]:
                return _make_completed_process(cmd, stdout=json.dumps(active_items))

            if cmd[:3] == ["gh", "label", "list"]:
                repo = ""
                if "--repo" in cmd:
                    repo = cmd[cmd.index("--repo") + 1]
                names = active_labels.get(repo, [])
                return _make_completed_process(
                    cmd, stdout=json.dumps([{"name": name} for name in names])
                )

            return _make_completed_process(
                cmd, stderr=f"Unexpected gh command in stub: {cmd}", returncode=1
            )

        return _runner

    return _factory
