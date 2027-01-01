<!-- Path: README.md -->
# p-mip

Standalone pure-Python CLI (`mip`) for extracting raw JSON data from GitHub Projects V2, open issues, and repository branches via the GitHub CLI (`gh`).

`p-mip` declares **zero Python runtime dependencies** (`dependencies = []` in `pyproject.toml`, Python `>=3.13`). It relies on a single external system dependency—the **GitHub CLI (`gh`)**—for authentication, pagination, and API transport instead of bundling HTTP or GraphQL libraries. That keeps the tool portable, fast to install, and easy to audit.

> **New here?** Read [Project History](docs/history.md) for the story behind `p-mip` and a few ideas on why you might use it.

## Prerequisites

* **Python 3.13+**
* **GitHub CLI (`gh`)** — the only external dependency, installed and authenticated (`gh auth login`)
* **At least one GitHub Project V2** — required to run live `mip` commands (`get`, `branches`, `config`) against your account or repository *(not required to run the test suite, which uses local mock fixtures)*

## Installation

### Standard (Runtime-Only) Install

Use [`pipx`](https://pipx.pypa.io/) to install `mip` globally in its own isolated environment so it is available from any project without polluting your system Python or other virtual environments:

```bash
pipx install git+https://github.com/glnnlhmn/p-mip.git
```

Verify the install:

```bash
mip -V
mip --help
```

*(To install a specific release tag, append `@v1.0.0` to the Git URL. You can check where `pipx` placed the isolated environment and `mip` executable anytime with `pipx list`, or `which mip` / `where mip`.)*

### Contributor / Development Install

Use an isolated virtual environment outside synced cloud folders (for example, `C:\venvs\p-mip` on Windows):

```bash
git clone https://github.com/<your-username>/p-mip.git
cd p-mip
python -m venv .venv
source .venv/bin/activate   # Windows Git Bash: source .venv/Scripts/activate
python -m pip install --upgrade pip setuptools wheel
pip install -e ".[dev]"
```

The `[dev]` extra installs `pytest`, `pytest-cov`, `ruff`, `black`, `mypy`, and `radon`. See [CONTRIBUTING.md](CONTRIBUTING.md) for the full first-time contributor walkthrough.

## CLI Reference

Global options:

| Option | Description |
| :--- | :--- |
| `-V`, `--version` | Show `p-mip <version>` and exit |
| `--config PATH` | Override the default `config/p_mip.toml` file path |
| `-h`, `--help` | Show help and exit |

### `mip get`

Extract raw JSON for projects or open issues.

| Flag | Description |
| :--- | :--- |
| `-p`, `--project NUM` | Target project number |
| `-P`, `--projects` | List all projects (cannot be combined with any other flag) |
| `-i`, `--issue NUM` | Target issue number (requires `-r/--repo`) |
| `-I`, `--issues` | List open issues (requires `-p/--project` or `-r/--repo`) |
| `-s`, `--sprint NUM` | Filter open issues by sprint (requires `-p/--project`; implies `-I`) |
| `-r`, `--repo OWNER/REPO` | Target repository in `<owner/repo>` format (requires `-i` or `-I`) |
| `-d`, `--details` | Include full metadata / body content |

Validation rules enforced by `src/p_mip/cli.py`:

* At least one target selector (`-p`, `-P`, `-i`, `-I`, or `-s`) is required.
* `-P/--projects` cannot be combined with any other flag.
* `-p/--project` cannot be combined with `-i/--issue` or `-r/--repo`.
* `-i/--issue` and `-I/--issues` are mutually exclusive.
* `-s/--sprint` cannot be combined with `-i/--issue` or `-r/--repo`.

Common examples:

```bash
mip get -P
mip get -p 5
mip get -p 5 -s 3 -I
mip get -r glnnlhmn/p-mip -i 24 -d
```

### `mip branches`

List branches across linked repositories.

| Flag | Description |
| :--- | :--- |
| `-p`, `--project NUM` | Target project number |
| `-r`, `--repo OWNER/REPO` | Filter to one repository |
| `-d`, `--details` | Include branch state (`active`, `merged`, `closed`) |

```bash
mip branches -p 5 -d
mip branches -r glnnlhmn/p-mip -d
```

### `mip config`

Read-only environment and schema verification against a target GitHub project.

If a `gh` command returns an unexpected JSON root, `mip config` exits with code 1
and reports the command and expected type under the corresponding `data.issues`
section. Owner, project, field and item queries expect objects. Label queries
expect arrays.

| Flag | Description |
| :--- | :--- |
| `-p`, `--project NUM` | Target project number (required) |

```bash
mip config -p 5
```

## JSON Output Envelopes

All runtime output is emitted as raw JSON via `src/p_mip/output.py` (`SCHEMA_VERSION = "1.0"`). By default (`pretty=False`), output is compact single-line JSON for piping into scripts and LLM/automation workflows.

> **Note:** Actual CLI output is **compact, single-line raw JSON** (not formatted like the examples below). The examples are indented here strictly for readability. *(There is no CLI flag for pretty-printed output yet, though `src/p_mip/output.py` already supports `pretty=True` internally.)*

### Success Envelope (`stdout`, exit code `0`)

```json
{
  "meta": {
    "tool": "p-mip",
    "version": "1.0.0",
    "schema_version": "1.0",
    "command": "get",
    "owner": "glnnlhmn",
    "owner_type": "user",
    "generated_at": "2026-12-31T21:27:30Z",
    "args": {}
  },
  "data": {}
}
```

### Error Envelope (`stderr`, exit code `1`)

```json
{
  "meta": {
    "tool": "p-mip",
    "version": "1.0.0",
    "schema_version": "1.0",
    "command": "get",
    "generated_at": "2026-12-31T21:27:30Z"
  },
  "error": {
    "code": "GH_API_ERROR",
    "message": "Human-readable description",
    "details": {}
  }
}
```

### Error Codes (`src/p_mip/errors.py`)

| Exception Class | Error Code | Exit Code |
| :--- | :--- | :--- |
| `GhNotFoundError` | `GH_NOT_FOUND` | `1` |
| `GhAuthError` | `GH_AUTH_ERROR` | `1` |
| `GhApiError` / `PMipError` | `GH_API_ERROR` | `1` |
| `GhInvalidJsonError` | `GH_INVALID_JSON` | `1` |
| `ConfigInvalidError` | `CONFIG_INVALID` | `1` |

## Configuration

* **`config/p_mip.toml`** — Runtime project configuration (overridable via `--config PATH`).
* **`config/p_mip.schema.toml`** — Project schema definition for field and label verification.
* **`crisp.toml`** — Governance manifest driving local Git hooks and CI quality gates (`pytest --cov-branch`, `radon cc`).

See [docs/configuration.md](docs/configuration.md) for details and rationale.

## Documentation

* [Project History](docs/history.md)
* [Architecture & Design Rationale](docs/architecture.md)
* [Configuration & Governance](docs/configuration.md)
* [Contributing Guide](CONTRIBUTING.md)
* [Contributors](CONTRIBUTORS.md)
* [Changelog](CHANGELOG.md)

## Repository Layout

```text
p-mip/
├── .github/workflows/ci.yml   # GitHub Actions quality gates (Ubuntu + Windows, Python 3.13)
├── config/
│   ├── p_mip.schema.toml      # Project schema contract
│   └── p_mip.toml             # Runtime config
├── crisp.toml                 # Hook & quality-gate manifest
├── docs/
│   ├── architecture.md        # Module map & design rationale
│   ├── configuration.md       # TOML config & governance guide
│   └── history.md             # Origin story & design pivots
├── pyproject.toml             # Packaging metadata (dependencies = [])
├── src/p_mip/
│   ├── cli.py                 # argparse dispatcher and exit-code routing
│   ├── config.py              # TOML loading & validation
│   ├── errors.py              # Typed exceptions & JSON error codes
│   ├── gh_client.py           # Subprocess wrapper around gh (UTF-8 safe)
│   ├── output.py              # Raw JSON envelope serializer (stdout/stderr)
│   └── commands/              # Subcommand handlers (get, branches, config)
├── tests/
│   ├── conftest.py            # Shared pytest fixtures
│   ├── fixtures/              # JSON payloads for hermetic tests
│   ├── test_packaging.py      # Zero-dependency & stdlib-only AST integrity checks
│   └── ...                    # Unit, regression, and integrity suites
├── CHANGELOG.md
├── CONTRIBUTING.md
├── CONTRIBUTORS.md
└── README.md
```

## License

See [LICENSE](LICENSE).