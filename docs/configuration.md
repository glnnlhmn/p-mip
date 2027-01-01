<!-- Path: docs/configuration.md -->
# Configuration Guide

`p-mip` uses a small set of TOML configuration files. Only **`config/p_mip.toml`** is used at runtime by the `mip` CLI; the others support schema validation, repository hygiene, and CI for contributors.

---

## 1. `config/p_mip.toml` (Required Runtime Config)

`config/p_mip.toml` is **required** when running `mip`. There is **no CLI flag or option to load a different config file**—`mip` always reads this file directly.

### Minimum Required Contents

The only section strictly required is **`[owner]`** with two keys:

```toml
[owner]
# GitHub user or organization login that owns the target project(s).
name = "glnnlhmn"

# Account type: "user" (personal account) or "org" (organization).
type = "user"
```

### Important Behavior & Caveats

- **Read-only reporting, not repo mutation:** Changes to `config/p_mip.toml` affect what `mip config` reports, **not** your actual GitHub repository or GitHub Project settings. For this file to be effective, its values need to match your real GitHub Project.
- **Do not remove fields that commands depend on:** Changing or removing expected project field definitions can cause CLI commands to fail. For example, removing the `Sprint` field definition will crash the `-s` (sprint) option.
- **Personal workflow fields:** Any additional fields beyond `[owner]` in the default `config/p_mip.toml` were included primarily to match the author's personal project management workflow. Keep them aligned with your own Project V2 board if you fork or adapt the config.

---

## 2. `config/p_mip.schema.toml` (Project Schema Definition)

`config/p_mip.schema.toml` defines the reference schema for validating and matching your GitHub Project V2 setup (such as expected fields, headers, and suggested views).

- It was separated from `config/p_mip.toml` so runtime ownership/connection settings stay minimal while project structure rules live in their own file.
- Keep it aligned with your actual Project V2 board if you customize fields or labels.

---

## 3. `crisp.toml` (Contributor Hook & CI Baseline)

`crisp.toml` defines the consistent baseline for client-side Git hooks and repository checks. It is stored as TOML so the setup can be adapted to other tools if desired in the future.

- **For users of `mip`:** You can ignore this file—it does not affect running `mip`.
- **For contributors:** Leave `crisp.toml` **unchanged** in pull requests so your branch passes the repository's CI checks.

---

## 4. `pyproject.toml` (Packaging & Dev Tool Settings)

`pyproject.toml` holds package metadata (`version = "1.0.0"`, `dependencies = []`) and configuration for the development tools (`pytest`, `ruff`, `black`, `mypy`, and `radon`).

### Why Both `black` and `ruff`?

`ruff format` is built to be a near drop-in replacement for `black` (~99.9% compatible), so they overlap heavily day-to-day. Keeping both provides a small safety net:

- **Canonical tie-breaker:** `black` is the original reference standard for "Black style" on rare edge cases (multi-line strings, parentheses, or comment placement).
- **Consistency across tooling:** Checking against both `black --check` and `ruff format --check` confirms zero divergence across editors, plugins, and CI environments.

As noted in [CONTRIBUTING.md](../CONTRIBUTING.md), please do not loosen tool rules in `pyproject.toml` to get a local check to pass—CI enforces the project's rules on pull requests.