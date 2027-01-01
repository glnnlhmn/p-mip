<!-- Path: CONTRIBUTING.md -->
# Contributing to p-mip

Welcome! If you're reading this because you're thinking about making your very first open-source contribution, you're in the right place.

`p-mip` is intentionally a small project with small, approachable issues. It isn't trying to be a huge, complicated framework. Part of the goal of this repository is to give newer contributors a comfortable place to practice the basics—forking a repo, cloning it locally, making a small change, running automated checks, and opening a pull request—without feeling overwhelmed.

Every PR here helps, no matter how small.

---

## 1. Before You Start (First-Time Setup)

You'll need these tools installed on your machine:
- **Python 3.13+**
- **Git** and the **GitHub CLI (`gh`)**, authenticated with `gh auth login`

### Fork and Clone the Repository

1. Click **Fork** in the top-right corner of the GitHub page for `glnnlhmn/p-mip`. That creates your own copy of the project under your GitHub account.
2. Clone **your fork** to your computer and move into the folder:

```bash
git clone https://github.com/<your-username>/p-mip.git
cd p-mip
```

### Set Up a Virtual Environment

A virtual environment keeps this project's developer tools separate from the rest of your computer:

```bash
python -m venv .venv
```

Activate it:

```bash
# macOS / Linux
source .venv/bin/activate

# Windows (Git Bash)
source .venv/Scripts/activate
```

Now install `p-mip` in editable mode along with the dev tools (`pytest`, `ruff`, `black`, `mypy`, and `radon`):

```bash
python -m pip install --upgrade pip setuptools wheel
pip install -e ".[dev]"
```

You can double-check that everything works by running:

```bash
mip -V
mip --help
```

> **Note on trying `mip` live:** You don't need a GitHub Project to run the test suite—every test uses local mock data in `tests/fixtures/`. However, if you want to run `mip` against live GitHub data (like `mip config -p <NUM>` or `mip get -p <NUM>`), you'll need at least one GitHub Project created in your account or forked repo first.

---

## 2. Good Things to Know About This Repo

- **Zero Python runtime dependencies:** `pyproject.toml` keeps `dependencies = []`. Code inside `src/p_mip/` only imports from the Python 3.13 standard library (plus other modules inside `p_mip`). An automated test in `tests/test_packaging.py` checks this for you. *(The only external dependency is the GitHub CLI, `gh`, which `p-mip` calls directly.)*
- **Small, focused modules:** CLI parsing (`cli.py`), calling `gh` (`gh_client.py`), JSON output (`output.py`), typed errors (`errors.py`), and subcommands (`commands/`) each live in their own file so changes stay easy to follow.
- **UTF-8 and LF line endings:** Source and documentation files use UTF-8 encoding and LF (`\n`) line endings.

---

## 3. Running the Quality Checks Locally

Before you open a pull request, run the same checks that GitHub Actions runs on every PR:

```bash
ruff format --check src/ tests/
black --check src/ tests/
ruff check src/ tests/
mypy src/ tests/
pytest --cov=p_mip --cov-branch --cov-fail-under=95
radon cc src/p_mip -s -a -n C
```

All of the settings for these tools live inside **`pyproject.toml`**.

> **Important:** Please don't loosen or change those tool settings in `pyproject.toml` just to get a check to pass. Adjusting them might make things look green on your own computer, **but the PR checks will still fail when tested against the project's rules in CI / on merge.** If you hit an error you don't understand, feel free to open a draft PR and ask—that's part of learning!

What the checks expect:
- **Formatting:** Zero diffs from `ruff format --check` and `black --check`.
- **Lint & Types:** Zero `ruff check` and zero `mypy` errors.
- **Tests & Coverage:** All tests pass with at least **95%** branch coverage across `src/p_mip`.
- **Complexity:** No Grade **C+** functions under `radon cc`.

---

## 4. Writing Tests

Every test in `tests/` uses one or more markers registered in `pyproject.toml`:
- `smoke` — Quick sanity checks
- `unit` — Fast, isolated in-memory tests
- `regression` — Edge cases and bug guards
- `integration` — Multi-component or subprocess tests
- `integrity` — Schema, contract, and zero-dependency checks

Tests should never call the live GitHub API—use the fixtures in `tests/conftest.py` and sample JSON files in `tests/fixtures/`.

---

## 5. Making Your Change & Opening a Pull Request

1. **Pick an issue:** Look for an open issue on GitHub (or open one first if you spotted something small to fix or improve).
2. **Create a branch:** Name your branch whatever makes sense to you—there's no required naming theme.

```bash
git checkout -b my-short-branch-name
```

3. **Make your change and run the checks** from Section 3.
4. **Update documentation (or open a docs issue):**
   - **No pull request is complete without documentation accounted for.** Either update the relevant docs/READMEs as part of your PR, **or** open a separate GitHub issue describing what needs to be updated and link it in your PR.
5. **Add yourself to `CONTRIBUTORS.md`:** If this is your first contribution, add your name (and GitHub handle) to [CONTRIBUTORS.md](CONTRIBUTORS.md).
6. **Commit your change using the repository's commit message format:**
   - This repository validates commit messages against its commit message template/rules—if your message isn't formatted correctly, the commit hook or checks will reject it.
   - Use a clear, plain descriptive title line with short bullet points summarizing what changed when needed:

```bash
git add .
git commit -m "Short description of what you changed" -m "- Summary of the specific update"
git push -u origin my-short-branch-name
```

7. **Open a Pull Request on GitHub:**
   - Fill out the PR template (`.github/pull_request_template.md`).
   - Link the issue using `Closes #<issue-number>`.
   - Wait for the automated checks (Ubuntu and Windows) to turn green.
8. **Review & Merge:**
   - You **cannot merge the PR yourself**—a maintainer will review your changes, leave feedback if anything needs tweaking, and merge it once CI passes.

Thanks for taking the time to contribute and help keep `p-mip` friendly and clean!