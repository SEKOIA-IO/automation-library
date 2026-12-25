# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.13.7

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`, and move the module configuration to pydantic 2

## 2026-01-09 - 1.13.6

### Fixed

- Add retries on transient HTTP errors

## 2026-01-08 - 1.13.5

### Fixed

- Add back the 1 millisecond to exclude the last fetched events from the next batch

## 2025-12-31 - 1.13.4

### Fixed

- Add an events cache with LRU eviction to prevent duplicate event processing
- Improve cursor management for better checkpoint persistence

## 2025-12-17 - 1.13.3

### Fixed

- Fix ConnectionError handling when the API is unreachable
- Update HTTP retry behavior

## 2024-06-06 - 1.13.2

### Fixed

- Fix the way to compute the lag on events, when no events were fetched from the API

## 2024-05-30 - 1.13.1

### Fixed

- Fix the way to compute the lag on events, when no events were fetched from the API

## 2024-05-28 - 1.13.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-02-13 - 1.12.1

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2023-11-22 - 1.11.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-09-27 - 1.9.7

### Changed

- add more logs

## 2023-09-25 - 1.9.6

### Fixed

- fixed incorrect logging messages

## 2023-09-18 - 1.9.5

### Added

- support the new endpoint 

## 2023-09-07 - 1.9.4

### Changed

- wait when failing to authenticate or forward events

## 2023-08-28 - 1.9.3

### Changed

- revert the join on groupIds

## 2023-08-21 - 1.9.2

### Changed

- join groupIds with a comma as separator
