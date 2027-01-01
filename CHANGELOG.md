<!-- Path: CHANGELOG.md -->
# Changelog

All notable changes to `p-mip` are documented in this file.

## [1.0.0] - 2026-12-31 ("First Light")

### Added
- Initial read-only CLI (`mip`) wrapping the GitHub CLI (`gh`) with consistent compact JSON output.
- Subcommands: `get`, `branches`, and `config`.
- Zero Python runtime dependencies (`dependencies = []`; requires Python 3.13+ and `gh`).
- Documentation suite: `README.md`, `CONTRIBUTING.md`, `CONTRIBUTORS.md`, `docs/history.md`, `docs/architecture.md`, and `docs/configuration.md`.
- Test suite with 230+ hermetic tests and local mock fixtures.