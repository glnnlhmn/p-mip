"""Path: tests/conftest.py

Root pytest configuration and shared fixtures for the p-mip test suite.

Operational Role:
    Provides universal, filesystem-isolated fixtures (synthetic TOML payload
    writers, valid runtime and schema config files, minimal schema variants,
    environment variable isolation, and mock CLI argument factories) so every
    test module in tests/ can run deterministically inside tmp_path without
    touching live repository configs or shell state.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

__version__ = "1.0.0+build.2"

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
# Shared pytest fixtures
# ------------------------------------------------------------------------------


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
