# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-15 - 1.8.7

### Fixed

- Stream every log file from disk and forward its events by batches, so memory usage no longer depends on the file size
- Persist each processed log file and the progress inside each interrupted log file, so a restart does not forward the same events again, whatever the order of the log files returned by Salesforce
- Persist the start of the first time window, so a restart before its end does not skip log files
- Keep the log files of the current time window deduplicated even when the window holds more files than the cache
- Wait with an exponential backoff, capped to 5 minutes, after an error instead of retrying immediately
- Add explicit timeouts to the Salesforce HTTP session and always delete the downloaded log file

### Changed

- Events are forwarded by batches of `PUSH_BATCH_SIZE` rows (default 10000). The `SIZE_TO_PROCESS` variable is no longer used

## 2026-12-12 - 1.8.6

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 2026-09-23 - 1.8.5

### Fixed

- Improve the validation of the base_url parameter as an URL with a scheme

## 2026-07-24 - 1.8.4

### Changed

- Increase file processing, in memory, to 500Mb

## 2026-05-04 - 1.8.3

### Changed

- Make the Salesforce connector run loop fully asynchronous

## 2026-05-04 - 1.8.2

### Changed

- Allow setting file processing thresholds from environment variables

## 2026-02-06 - 1.8.1

### Fixed

- Update encode params

## 2026-02-02 - 1.8.0

### Added

- Cached Timestepper for orchestrating event collection with configurable time windows
- Provide Log file ID cache to prevent re-processing duplicate files
- New configuration parameters `initial_hours_ago` and `timedelta`

### Changed

- Event collection now uses bounded time windows instead of open-ended queries
- Improved lag monitoring with proper EVENTS_LAG metric calculation

## 2026-01-19 - 1.7.4

### Changed

- Throw critical error if unable to use refresh token
- Update sekoia-automation-sdk to 1.22.1

## 2025-12-22 - 1.7.3

### Fixed

- Fix the default value for Daily logs fetching

## 2025-09-18 - 1.7.2

### Fixed

- Add retry on auth error

## 2025-09-18 - 1.7.1

### Changed

- Change the way to compute the filters for the query

### Fixed

- Change the way to define the log type

## 2024-10-30 - 1.7.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-05-28 - 1.6.1

### Changed

- Add an option to fetch `Daily` logs

## 2024-05-28 - 1.6.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-04-24 - 1.5.4

### Changed

- Remove the beta flag from the connector

## 2024-02-13 - 1.5.3

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2024-02-02 - 1.5.2

### Fixed

- Fix on the configuration option for frequency

## 2024-02-02 - 1.5.1

### Added

- Configuration option for frequency

## 2024-01-24 - 1.4.12

### Added

- Configuration option for salesforce api rate limit.
- Correct log message when is unable to authorize with salesforce api.

## 2023-11-21 - 1.4.11

### Fixed

- Fix connector startup problems

## 2023-11-08 - 1.4.8

### Fixed

- Fix rate limiting and change configuration of the module

## 2023-11-08 - 1.4.6

### Fixed

- Fix metrics

## 2023-09-28 - 1.3.0

### Changed

- Change the way of how events pushed to the intake. Use async wrapper for that

## 2023-07-20 - 1.2.5

### Added

- add beta flag

## 2023-06-13 - 1.0.0

### Added

- initial version of the connector
