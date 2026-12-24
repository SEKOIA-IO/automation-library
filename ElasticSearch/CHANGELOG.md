# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-23 - 1.1.1

### Changed

- Update Python dependencies (incl. `sekoia-automation-sdk` 1.32.1)

## 2026-12-16 - 1.1.0

### Added

- Add support for Fission execution engine.

### Changed

- Migrate module packaging from Poetry to uv (with ruff and mypy).
- Upgrade to Python 3.14.
- Remove unused dependencies.
- Upgrade sekoia-automation-sdk to 1.30.1.

### Fixed

- Fix the code style issues reported by ruff.

## 2026-12-14 - 1.0.2

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`, and move the models to pydantic 2
- Remove the unused `orjson` dependency

## 2025-04-24 - 1.0.1

### Added

- Added configurable action timeout

## 2025-04-17 - 1.0.0

### Added

- Initial release of the module
