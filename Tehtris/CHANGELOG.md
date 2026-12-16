# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.16.3

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`, and move the module configuration to pydantic 2

## 2026-10-16 - 1.16.2

### Changed

- Clarify that the alternative url must be the full base URL of the TEHTRIS API

## 2025-09-01 - 1.16.1

### Changed

- Add rate limiting
- Improve logging

## 2024-11-07 - 1.16.0

### Changed

- Save the progress

## 2024-10-30 - 1.15.3

### Fixed

- Fix the filter that removes duplicated events.

## 2024-10-22 - 1.15.2

### Fixed

- Remove duplicates from results when fetch new events from the API

## 2024-05-30 - 1.15.1

### Fixed

- Fix the way to compute the lag on events, when no events were fetched from the API

## 2024-05-28 - 1.15.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-02-13 - 1.14.2

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2024-01-19 - 1.13.1

### Fixed

- Add timeout to HTTP requests

## 2023-11-22 - 1.13.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-11-14 - 1.12.2

### Fixed

- add more details when facing issues with responses from Tehtris

## 2023-11-14 - 1.12.1

### Fixed

- add more details when facing issues with responses from Tehtris

## 2023-10-26 - 1.12.0

### Added

- add the ability to change the url to use to contact the Tehtris API
