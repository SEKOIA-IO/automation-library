# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.16.2

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`
- Remove the unused `orjson` dependency
- Support Python 3.11, which the CI uses to test the module (the image still runs Python 3.12)

## 2026-06-25 - 1.16.1

### Changed

- Do not use cursor if it's older than one week ago
- Upgrade dependencies

## 2026-02-05 - 1.16.0

### Changed

- Upgrade sekoia-automation-sdk
- Change the logging system
- Split the queue size and decrease the default size of the queue for the API responses

### Fixed

- Fix the transformer to forward the events in batches

## 2025-10-08 - 1.15.3

### Changed

- Replace requests direct calls by an API client with retries and rate limiting

## 2025-09-18 - 1.15.2

### Fixed

- Stop the increase of the timestepper when facing API errors

### Changed

- Log a critical error when the connector is misconfigured (Authentication errors)

## 2025-09-09 - 1.15.1

### Changed

- Change the description and the default value for the `api_domain_name` parameter

## 2024-09-10 - 1.15.0

### Added

- Added saving last seen timestamp

## 2024-05-28 - 1.14.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-02-13 - 1.13.1

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2023-11-22 - 1.12.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-11-09 - 1.11.2

### Fixed

- Fix connector

## 2023-11-08 - 1.11.1

### Fixed

- Fix metrics
