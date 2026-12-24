# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-23 - 2.19.4

### Changed

- Update Python dependencies (incl. `sekoia-automation-sdk` 1.32.1)

## 2026-12-21 - 2.19.3

### Fixed

- Device asset connector: read the IP and MAC address lists separated by spaces, as the WithSecure API returns them, and not only by commas; a device with several IP addresses in a list lost all of them
- Device asset connector: change the declared mapping of the IP address list, so that the SDK collects every device again once after the upgrade, after a delay of up to 3 hours, and existing assets get their addresses

## 2026-12-15 - 2.19.2

### Changed

- Update `sekoia-automation-sdk` to 1.30.1

## 2026-12-12 - 2.19.1

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 2026-12-09 - 2.19.0

### Added

- Add the device asset connector
- Add the account validator

## 2026-12-08 - 2.18.1

### Changed

- Upgrade structlog to 26.1.0 and remove its upper bound.
- Upgrade tenacity to 9.2.1 and remove its upper bound.
- Rebuild the module with the improved Fission packaging script.

## 2026-12-02 - 2.18.0

### Added

- Add support for Fission execution engine.

### Changed

- Use the same Docker image (Python 3.14 on Debian bookworm) and development tooling as the other modules.
- Remove unused dependencies.
- Declare the dependencies imported directly by the module.
- Upgrade sekoia-automation-sdk to 1.29.0.

### Fixed

- Use the public `data_path` of sekoia-automation-sdk instead of its private `_data_path` attribute.

## 2026-09-15 - 2.17.1

### Fixed

- Cap the security events start date to the last 30 days before every request to avoid the API rejecting requests whose `persistenceTimestamp` range exceeds 30 days, including for long-running processes that receive no events
- Configure mypy `files` so the CI type-checks the module

## 2026-09-15 - 2.17.0

### Changed

- Migrated module from Poetry to uv

## 2025-10-20 - 2.16.4

### Fixed

- Fix the serialisation of arrays in the form of a URL-encoded payload

## 2025-10-20 - 2.16.3

### Fixed

- Fix parsing error for unsupported characters in event  

## 2025-10-15 - 2.16.2

### Fixed

- Ignore empty objects returned by list devices action

## 2024-11-22 - 2.16.1

### Changed

- Upgrade sekoia-automation-sdk

## 2024-09-19 - 2.16.0

### Added

- Added action to enumerate processes
- Added action to kill thread
- Added action to kill process

## 2024-09-09 - 2.15.1

### Fixed

- Fix iteration on list detections for incidents

## 2024-05-28 - 2.15.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-05-28 - 2.14.5

### Changed

- Change the way to compute the lag

## 2024-05-23 - 2.14.4

### Fixed

- Add result model to update incident action

## 2024-05-23 - 2.14.3

### Fixed

- Add result model to actions

## 2024-05-17 - 2.14.2

### Changed

- Increase the frequency between the calls when fetching events
- Add the transaction id when logging an HTTP error

### Fixed

- Add a retry strategy when facing errors during events fetching

## 2024-05-07 - 2.14.0

### Changed

- Add response field classes
- Update some methods
- Add exponential backoff retry strategy on authentication requests

## 2024-04-22 - 2.13.7

### Changed

- Add missing read rights when creating WithSecure API client

## 2024-04-03 - 2.13.6

### Changed

- Add read rights when creating WithSecure API client

## 2024-03-14 - 2.13.5

### Fixed

- Fix issue with some actions

## 2024-02-13 - 2.13.2

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2023-11-22 - 2.11.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-11-22 - 2.10.1

### Fixed

- Fix the identifier of the new action

## 2023-11-22 - 2.10.0

### Added

- Add new action to scan devices for malwares

## 2023-10-24 - 2.9.0

### Changed

- Update dependencies

## 2023-10-02 - 2.8.0

### Changed

- Remove the beta flag
