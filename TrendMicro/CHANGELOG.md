# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-18 - 1.7.3

### Fixed

- Trend Micro Email Security: collect all the pages of results instead of only the first one
- Trend Micro Email Security: persist the checkpoint once all the pages are pushed and deduplicate events across pages and runs
- Trend Micro Email Security: retry the window when a page behind a `nextToken` fails, is empty or raises an exception, or when the intake push fails, without pushing the pages already collected again
- Trend Micro Email Security: convert the API dates as UTC instead of the local time of the container
- Trend Micro Email Security: accept event dates with fractional seconds
- Trend Micro Email Security: bound each collected window to one hour so that a backlog is drained over several runs, each one saving its checkpoint
- Trend Micro Email Security: collect up to 5 minutes before now and move the checkpoint to the end of each complete window, so that logs indexed late by the API are not skipped and a quiet tenant no longer polls an ever-growing window
- Trend Micro Email Security: remember pushed events even when their `genTime` is missing or invalid, keep remembering the events newer than the checkpoint, and always release the context lock on errors
- Fix the type annotation of `intake_key` in the development runner for Pydantic v2

## 2026-12-12 - 1.7.2

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 2026-11-05 - 1.7.1

### Changed

- Increase authentication error retries to 10 attempts before stopping the connector 

## 2026-11-03 - 1.7.0

### Changed

- Migrated module from Poetry to uv
- Upgraded sekoia-automation-sdk to 1.27.0 and moved to Python 3.14
- Migrated Pydantic v1 models to Pydantic v2

## 2026-11-03 - 1.6.5

### Fixed

- Vision One: retry on 401/403 and log a critical error only after repeated authentication failures

## 2026-03-24 - 1.6.4

### Changed

- Log server response in case of an error
- Ignore trailing slashes in configured URL
- Update dependencies

## 2025-08-08 - 1.6.2

### Changed

- Moved VisionOne to a separate automation module

## 2025-04-02 - 1.6.1

### Changed

- Persist latest pushed events to local cache

## 2024-12-09 - 1.6.0

### Added

- Added Trend Micro Vision One OAT connector

## 2024-12-03 - 1.5.2

### Changed

- Changed metrics labels for Workbench alerts

## 2024-11-25 - 1.5.0

### Added

- Added Trend Micro Vision One Workbench connector

## 2024-05-28 - 1.4.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-04-24 - 1.3.2

### Changed

- Remove the beta flag from the connector

## 2024-02-13 - 1.3.1

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2023-11-23 - 1.2.0

### Added

- Collecting events lag metric

## 2023-11-22 - 1.1.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-10-17 - 1.0.0

### Added

- initial version of the connector
