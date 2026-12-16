# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-16 - 1.2.3

### Changed

- Update `sekoia-automation-sdk` to 1.32.0 and the AWS dependency, so that the S3 logs connector keeps forwarding events after an error recreates its event loop (it failed every push with `Event loop is closed`)

## 2026-12-12 - 1.2.2

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 2026-11-12 - 1.2.1

### Changed

- Upgrade AWS dependency

## 2026-11-12 - 1.2.0

### Changed

- Migrated module from Poetry to uv (Python 3.14, ruff, mypy, mise)
- Upgrade dependencies
- Migrate configuration to pydantic v2

## 2026-05-04 - 1.1.9

### Fixed

- manifest with OIDC fields

## 2026-05-04 - 1.1.8

### Changed

- Change the default message visibility timeout to 5 minutes

## 2026-02-18 - 1.1.7

### Changed

- Upgrade dependencies (AWS automation module included)

## 2026-02-12 - 1.1.6

### Changed

- Upgrade AWS dependency

## 2025-04-07 - 1.1.5

### Fixed

- Read the S3 object as an async generator to avoid loading and reading the entire object into memory.

## 2025-03-22 - 1.1.4

### Changed

- Refactor the way to read and extract the records from the S3 Objects.
  Previously: S3 objects were entirely loaded into memory and processed as whole files.
  Now: A streaming approach is used to extract each record individually, improving memory efficiency and performance.

## 2025-03-04 - 1.1.3

### Changed

- Upgrade dependencies

## 2025-03-04 - 1.1.2

### Changed

- Upgrade AWS dependency

## 2025-03-04 - 1.1.1

### Changed

- Upgrade AWS dependency

## 2024-05-28 - 1.1.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-05-21 - 1.0.2

### Added

- Add a metric for discarded events

## 2024-05-15 - 1.0.1

### Fixed

- Fix the command for the connector
