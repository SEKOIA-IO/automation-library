# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-15 - 1.24.0

### Added

- Add the Google Workspace device asset connector

### Changed

- Require `sekoia-automation-models` 1.8.0

### Fixed

- Wait for the frequency between two cycles of the Google Workspace user asset connector

## 2026-12-14 - 1.23.3

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 2026-11-27 - 1.23.2

### Changed

- Add the Feature Flags section but leave it empty

## 2026-11-27 - 1.23.1

### Changed

- Delete the feature flag

## 2026-11-04 - 1.23.0

### Added

- Add the Google Workspace user asset connector
- Add an account validator checking the service account key

### Changed

- Upgrade `sekoia-automation-sdk` to 1.26.0

## 2026-06-17 - 1.22.2

### Changed

- Upgrade dependencies

## 2026-04-30 - 1.22.1

### Fixed

- Use default connector configuration inheritance.

## 2026-01-09 - 1.22.0

### Added

- Added university domain field

## 2025-08-05 - 1.21.6

### Changed

- Upgrade sekoia-automation-sdk

## 2025-02-28 - 1.21.5

### Changed

- Change timedelta default value

## 2025-02-04 - 1.21.4

### Changed

- Change the name of the google report connector

## 2024-11-07 - 1.21.3

### Added

- Add chromeOS

## 2024-11-06 - 1.21.2

### Fixed

- Fixed secrets

## 2024-10-24 - 1.21.1

### Added

- Add some other services

## 2024-10-14 - 1.21.0

### Added

- Add vault service

## 2024-07-25 - 1.20.8

### Fixed

- Fix the list of application for the Google report connector

## 2024-07-23 - 1.20.7

### Fixed

- Fix the pagination of events

## 2024-07-22 - 1.20.6

### Fixed

- Change the way to catch back the delay with the timestepper

## 2024-07-02 - 1.20.5

### Changed

- Catch some network exceptions

## 2024-07-01 - 1.20.4

### Changed

- Change days to hours for start_time variable

## 2024-06-26 - 1.20.3

### Changed

- Fix configuration

## 2024-06-25 - 1.20.2

### Changed

- Delete application_name from required fields

## 2024-06-25 - 1.20.1

### Changed

- Fix login configuration problem

## 2024-06-24 - 1.20.0

### Changed

- Add login json
- Add timestepper for both login and other services

## 2024-05-28 - 1.19.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-04-24 - 1.18.4

### Changed

- Remove the beta flag from the connector

## 2024-04-11 - 1.18.3

### Changed

- Add http exception
- Update google package
- Change timestamp storage 

## 2024-03-07 - 1.18.2

### Added

- Add the nextkey condition

## 2024-03-07 - 1.18.1

### Added

- Add some exceptions
- Update google api sdk library

## 2024-03-06 - 1.18.0

### Changed

- Change the timestamp logic

## 2024-02-13 - 1.17.3

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2024-02-08 - 1.17.2

### Fixed

- Fix the shutdown method on the PubSub Connector

## 2023-11-22 - 1.16.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-09-11 - 1.14.11

### Changed

- Reduce the number of authorized applications

## 2023-09-07 - 1.14.10

### Changed

- Fix the way to handle the HTTP exceptions

## 2023-09-06 - 1.14.9

### Changed

- Fix the parameter application_name

## 2023-09-04 - 1.14.7

### Changed

- Allow the Report API connector to fetch events for all google applications

## 2023-09-01 - 1.14.6

### Changed

- Switch to BETA flag

## 2023-08-10 - 1.14.2

### Changed

- Add ALPHA flag

## 2023-08-10 - 1.14.1

### Added

- Add google reports drive connector
