
# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-24 - 1.1.6

### Fixed

- Fix NextGen connectors losing events when forwarding to the intake fails: a time window is now retried until the intake acknowledges all its events. The accepted events of a partially accepted page are forwarded again at each retry
- Wait between the retries of a failed time window in NextGen connectors (up to 60 seconds), and log an error when the intake keeps refusing its events
- Fix NextGen connectors losing the remaining pages of a time window when they are stopped in the middle of it
- Send a critical log, which stops the connector, only when Ubika refuses the refresh token in NextGen connectors: outages of the authorization server and network failures are now logged as errors and retried
- Discard, with a warning, the NextGen events that exceed the size limit of the intake in bytes: the ones with multi-byte characters were pushed and refused
- Fix NextGen connectors failing on events that contain invalid Unicode characters or very large integers
- Save the starting point of NextGen connectors as soon as the API answers, so that a restart before the end of the first time window does not skip events

### Changed

- Update `sekoia-automation-sdk` to 1.32.2
- Retry a push to the intake for 5 minutes instead of one hour in NextGen connectors, before retrying the time window

## 2026-12-12 - 1.1.5

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0
- Move the module and connector configurations to pydantic 2, as SDK 1.30 requires

## 2026-12-09 - 1.1.4

### Fixed

- Fix NextGen connectors replaying old events: each batch stops paginating at the end of its time window, as the next pages are not bounded by `filters.toDate`
- Log a warning when NextGen events have no valid timestamp, as the end of the time window cannot be detected for them

## 2026-08-21 - 1.1.3

### Changed

- Reduce the maximum event lookback period to one week.

## 2026-05-15 - 1.1.2

### Added

- Add a different waiting flow for retries due to network errors

## 2026-06-04 - 1.1.1

### Fixed

- Refactor NextGen HTTP client lifecycle: change from `@cached_property` to explicit `@property` with `_client` state management, ensuring proper cleanup and preventing closed-client reuse errors on connector restart

## 2026-05-22 - 1.1.0

### Added

- Add new `connector_ubika_cloud_protector_next_gen_traffic_logs` connector

### Changed

- Refactor `next_gen` connectors and reduce code duplication by creating the `connector_ubika_cloud_protector_next_gen_base` connector
- Rename `connector_ubika_cloud_protector_next_gen` -> `connector_ubika_cloud_protector_next_gen_alerts`

## 2026-02-09 - 1.0.8

### Added

- Add timestepper to avoid timeouts on large data fetches

## 2026-02-03 - 1.0.7

### Fixed

- Decrease the level of the error when facing a timeout with the authentication API

## 2026-01-30 - 1.0.6

### Changed

- Update token sooner (60s instead of 30s)
- Use retries for authentication timeout

## 2026-01-07 - 1.0.5

### Changed

- Remove beta flag from Ubika Cloud Protector Next Gen connector and trigger

## 2025-12-11 - 1.0.4

### Changed

- Replace `requests` library by `httpx`, with the HTTP/2.0 support, for making HTTP requests
- Deprecate the old connectors

## 2025-11-28 - 1.0.3

### Fixed

- Add jitter strategy to retry mechanism to avoid thundering herd issue
- Increase timeout for API requests to 5 minutes
- Decrease checkpoint ignore_older_than to 7 days
- Decrease the batch size to 200 events per request


## 2025-06-11 - 1.0.2

### Added

- Add new connector and trigger for Ubika Cloud Protector Next Gen

## 2024-09-02 - 1.0.1

### Fixed

- Fix the way to compute the lag on events, when no events were fetched from the API

## 2024-05-28 - 1.0.0

### Changed

- Upgrade sekoia-automation-sdk
