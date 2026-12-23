# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-23 - 1.5.5

### Changed

- Update Python dependencies (incl. `sekoia-automation-sdk` 1.32.1)

## 2026-12-15 - 1.5.4

### Changed

- Update `sekoia-automation-sdk` to 1.30.1

## 2026-12-12 - 1.5.3

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 2026-12-01 - 1.5.2

### Fixed

- Replace `/tmp` with a symlink to `/dev/shm` to support read-only root filesystems.

## 2026-11-30 - 1.5.1

### Changed

- Update Python dependencies (incl. `sekoia-automation-sdk` 1.29.0).

## 2026-10-02 - 1.5.0

### Added

- Add support for Fission execution engine.

### Changed

- Move from Poetry to `uv`.
- Move to Python 3.14.
- Apply Ruff.

### Fixed

- Update typing to make Mypy happy.

## 2025-12-11 - 1.4.7

### Fixed

- Fix the maximum duration in the Wait action

## 2025-12-02 - 1.4.6

### Changed

- Add field for named timezones to Get Current Time action
- Upgrade sekoia-automation-sdk

## 2024-11-14 - 1.4.5

### Added

- Add the ability to define the accuracy of the time helper
- Add logs to the Wait action

## 2024-11-04 - 1.4.4

### Added

- Add a time helper to sleep duration more accurately

### Fixed

- Use the accurate sleep in the Wait action

## 2024-10-18 - 1.4.1

### Changed

- Add groupby action

## 2024-05-28 - 1.4.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-01-08 - 1.3.1

### Fixed

- Little fix in the declaration

## 2023-12-20 - 1.3.0

### Added

- Add password generator action

## 2023-11-22 - 1.2.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-11-14 - 1.0.4

### Fixed

- Fix the return of the action GetCurrentTime

## 2023-11-13 - 1.0.3

### Fixed

- Normalize the action

## 2023-11-09 - 1.0.2

### Fixed

- Add description for the action GetCurrentTimeAction

## 2023-09-01 - 1.0.1

### Added

- Add `Wait` action


## 2023-06-12 - 1.0.0

### Added

- Initial version of the module
