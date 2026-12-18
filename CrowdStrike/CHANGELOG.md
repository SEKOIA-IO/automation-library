# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 1.13.4 - 2026-12-16

### Changed

- Update `sekoia-automation-sdk` to 1.32.0 and the AWS dependency, so that the Telemetry connector keeps forwarding events after an error recreates its event loop (it failed every push with `Event loop is closed`)

## 1.13.3 - 2026-12-12

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 1.13.2 - 2026-11-13

### Fixed

- Fix the module configuration with a missing field

## 1.13.1 - 2026-11-12

### Changed

- Upgrade AWS dependency

## 1.13.0 - 2026-11-12

### Changed

- Migrate the module from Poetry to uv, Ruff and Python 3.14
- Migrate the configuration models to Pydantic v2
- Upgrade dependencies

## 1.12.5 - 2026-04-10

### Fixed

- Fix the autimation module following changes in the AWS automation module

## 1.12.4 - 2026-02-18

### Changed

- Upgrade AWS dependency

## 1.12.3 - 2025-10-23

### Added

- Add the ability to define the SQS message visibility timeout through env variable

## 1.12.2 - 2025-10-23

### Fixed

- Crowdstrike SQS Configuration bugfix

## 1.12.1 - 2025-10-22

### Fixed

- Crowdstrike SQS Configuration

## 1.12.0 - 2025-09-23

### Changed

- Fix OOM when working with large amounts of data

## 1.11.0 - 2024-10-30

### Changed

- Upgrade sekoia-automation-sdk

## 1.10.2 - 2024-09-30

### Fixed

- Set MessageVisibility to one minute

## 1.10.1 - 2024-07-09

### Changed

- Filter on specific event_simpleName values

## 1.10.0 - 2024-05-28

### Changed

- Upgrade sekoia-automation-sdk

## 1.9.1 - 2024-02-13

### Changed

- Change event_lags metrics from Histogram to Gauge

## 1.8.2 - 2023-11-21

### Fixed

- Fix connector startup problems

## 1.8.1 - 2023-11-08

### Fixed

- Fix metrics

## 1.7.1 - 2023-10-02

### Changed

- Remove the alpha/beta flag

## 1.7.0 - 2023-09-28

### Changed

- Change the way of how events pushed to the intake. Use async wrapper for that

## 1.6.4 - 2023-09-04

### Fixed

- Change the way to set the maximum number of messages got when reading the SQS queue

## 1.6.2 - 2023-08-28

### Fixed

- Use custom async client session instead of `requests`

## 1.6.1 - 2023-08-25

### Fixed

- Add more logs
- Fix the way to read the content of objects

## 1.2.0 - 2023-08-10

### Fixed

- Parallel processing of files should not block pushing events to intake

## 1.1.1 - 2023-06-21

### Fixed

- Properly declare the `queue_url` parameter in the collector configuration

## 1.1.0 - 2023-06-20

### Added

- Introduce the optional configuration parameter `queue_url` to specify the url of the SQS queue
