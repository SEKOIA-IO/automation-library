# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.15.1

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`, and move the models to pydantic 2

### Fixed

- Export analysis result: read `is_full` as a boolean, as GLIMPS expects
- Deprecated file submission: log the request error when retries are exhausted (the SDK removed `log_timeout_error`)

## 2026-01-12 - 1.15.0

### Fixed

- Fix submit file action

### Changed

- Upgrade sekoia-automation-sdk

## 2025-06-18 - 1.14.3

### Changed

- Rename [TEST] actions now in GA

## 2024-11-14 - 1.14.0

### Added

- Waitfor action: submit a file to GLIMPS detect and wait for analysis to finish
- Get status action: get GLIMPS detect profile status
- Export submission: export analysis result in a given format and layout

### Changed

- Upgrade sekoia-automation-sdk
- Use GLIMPS py-gdetect client to perform actions

## 2024-05-28 - 1.13.0

### Changed

- Upgrade sekoia-automation-sdk

## 2023-11-22 - 1.12.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1
