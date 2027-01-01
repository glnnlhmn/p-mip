<!-- Path: docs/architecture.md -->
# Architecture & Design Rationale

This document explains *how* `p-mip` is structured and *why* key architectural decisions were made.

---

## 1. Core Design Philosophy

### Why Zero Runtime Dependencies?
`p-mip` declares `dependencies = []` in `pyproject.toml` and restricts `src/p_mip/` imports strictly to the Python 3.13 standard library (enforced by `tests/test_packaging.py`).
- **Portability:** Any environment with Python 3.13+ and `gh` can install and run `mip` without resolving third-party dependency trees or version conflicts.
- **Security & Auditability:** Fewer dependencies mean a smaller supply-chain surface and faster clean-environment installs.

### Why Wrap `gh` Instead of Calling GitHub APIs Directly?
Rather than bundling `requests`, `httpx`, or GraphQL clients and re-implementing OAuth/token management, `p-mip` delegates authentication, SSO handling, and API transport to the GitHub CLI (`gh`). Users authenticate once with `gh auth login`, and `p-mip` immediately works across user and organization projects.

### Why Raw JSON Envelopes?
`p-mip` separates **data extraction** from **presentation**. By emitting deterministic JSON envelopes (`meta` + `data` on `stdout`, `meta` + `error` on `stderr`) with `schema_version = "1.0"`, downstream shell pipelines, scripts, and AI workflows can parse output reliably without scraping fragile terminal tables.

---

## 2. Module Map

```text
src/p_mip/
├── __init__.py       # Package version (__version__ = "1.0.0")
├── __main__.py       # Supports `python -m p_mip`
├── cli.py            # argparse parser, 7x7 option validation, exit-code routing
├── config.py         # TOML loading and runtime config resolution
├── errors.py         # Typed exceptions mapped to stable JSON error codes
├── gh_client.py      # UTF-8 subprocess wrapper around `gh`
├── output.py         # Keyword-only JSON envelope serializer (stdout / stderr)
└── commands/
    ├── branches.py   # `mip branches` handler
    ├── config.py     # `mip config` handler
    └── get.py        # `mip get` handler
```

---

## 3. Notable Implementation Decisions

- **Keyword-Only Serializer Contract (`output.py`):** `emit_success()` and `emit_error()` enforce keyword-only arguments to prevent positional mis-ordering bugs across callers. Default output is compact single-line JSON; `pretty=True` uses `json.dumps(..., indent=2)` (valid JSON, never Python `pprint`).
- **Explicit Stream Isolation:** Success envelopes go strictly to `sys.stdout` (exit code `0`) and error envelopes go strictly to `sys.stderr` (exit code `1`), so redirecting `stdout` to a JSON parser never breaks on an error message.
- **Explicit UTF-8 Subprocess Decoding (`gh_client.py`):** Windows defaults to `cp1252` in subprocess text mode, which corrupts em-dashes and non-ASCII characters in GitHub issue titles/bodies. Forcing UTF-8 prevents mojibake and `UnicodeDecodeError`.
- **Table-Driven Argument Validation (`cli.py`):** Validation rules for `mip get` are split into declarative pre-implication (`-s` implies `-I`) and post-implication tuples, keeping cyclomatic complexity low (well under the `radon cc` Grade C+ ceiling).
