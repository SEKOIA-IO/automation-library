# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-01 - 1.1.0

### Added

- Add support for Fission execution engine.

### Changed

- Migrate module packaging from Poetry to uv (with ruff and mypy).
- Upgrade to Python 3.14.
- Remove unused dependencies.
- Upgrade sekoia-automation-sdk to 1.29.0.

### Fixed

- Fix the code style issues reported by ruff.
- Use Pydantic v2 models for the module configuration and the action arguments, as required by sekoia-automation-sdk 1.29.0.

## 2025-04-24 - 1.0.1

### Added

- Added configurable action timeout

## 2025-04-17 - 1.0.0

### Added

- Initial release of the module
