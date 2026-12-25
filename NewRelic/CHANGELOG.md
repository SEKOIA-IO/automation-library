# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 1.2.1 - 2026-12-23

### Changed

- Update Python dependencies (incl. `sekoia-automation-sdk` 1.32.1)

## 1.2.0 - 2026-12-16

### Added

- Add support for Fission execution engine.

### Changed

- Migrate module packaging from Poetry to uv (with ruff and mypy).
- Upgrade to Python 3.14.
- Declare the dependencies imported directly by the module.
- Use absolute imports in the module package.
- Upgrade sekoia-automation-sdk to 1.30.1.

### Fixed

- Update typing to make Mypy happy.

## 1.1.2 - 2026-12-14

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`, and move the module configuration to pydantic 2

## 1.1.1 - 2026-01-22

### Changed

- Return relative file path

## 1.1.0 - 2026-01-16

### Added

- Added option to save query results to a file

## 1.0.2 - 2025-12-10

### Fixed

- Fix the output of the NRQL action

## 1.0.1 - 2025-12-08

### Fixed

- Change the category of the module

## 1.0.0 - 2025-11-26

### Added

- Initial release of the module.
