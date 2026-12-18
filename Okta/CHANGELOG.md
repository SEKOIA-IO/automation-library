# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-12 - 2.11.3

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 2026-11-24 - 2.11.2

### Fixed

- Device asset connector: send the display name as hostname only when it is a usable hostname, lowercased and cut to its first label with the rest in `device.domain`; skip the device otherwise

## 2026-11-17 - 2.11.1

### Fixed

- Fix the device and user asset connectors stopping at start with "There is no current event loop in thread 'MainThread'" on Python 3.14: they now run their main loop in a new event loop

## 2026-09-10 - 2.11.0

### Changed

- Migrated module from Poetry to uv

## 2026-09-09 - 2.10.6

### Fixed

- Fix duplicated events in the system logs connector on restart during a large fetch: the checkpoint was only persisted after a full pagination drain, so a restart mid-drain replayed events already forwarded but no longer present in the bounded dedup cache. The checkpoint is now persisted after each page is pushed, bounding the replay to a single page that the cache fully deduplicates.

## 2026-08-21 - 2.10.5

### Fixed

- Account validation now reports the real error to the platform instead of "Unknown error": the validator calls `self.error()` so the message reaches the UI, and falls back to `str(err)`/`repr(err)` when the Okta SDK error carries an empty `message`.

## 2026-06-16 - 2.10.4

### Fixed

- Fix duplicated events in the system logs connector: the dedup cache and the checkpoint were sharing the same `context.json` file and overwriting each other on disk, causing one of them to be lost on restart. The dedup cache is now stored in a dedicated `events_cache.json` file (with backward-compatible migration from `context.json`).

## 2026-04-24 - 2.10.3

### Fixed

- Fix account validator to detect authentication failures.

## 2026-04-21 - 2.10.2

### Changed

- Upgrade `sekoia-automation-sdk` to 1.22.5 and add Okta device models for full API responses

## 2026-03-29 - 2.10.1

### Changed

- Update the yaml file for asset connector

## 2026-03-12 - 2.10.0

### Added

- Add `imei`, `udid`, and `lastSeen` fields to Okta device model
- Add `name`, `udid`, `imei_list`, `first_seen_time`, `is_trusted`, and `uid_alt` fields to device asset output
- Add organization mapping from user profile fields (organization, department, domain)
- Add user enrichments with access control data (enabled status, last login, last password change)

### Fixed

- Fix Okta SDK attribute names to use snake_case (`first_name`, `last_name`, `display_name`)
- Fix URL query parameter construction for device pagination (remove extra `/`)
- Make `osVersion` optional in device profile model
- Remove OS version from `get_device_os` to avoid errors on missing version data
- Fix `type_uid` value in user OCSF model
- Improve disk encryption type handling with `BITLOCKER` and `FILEVAULT` support


## 2026-02-20 - 2.9.0

### Added

- Add get_device_type method to automatically classify devices as Desktop (Windows/macOS), Mobile (iOS/Android), or Other based on platform

## 2026-02-18 - 2.8.15

### Fixed

- Fix async implementation of update_checkpoint method in asset connectors

## 2026-02-11 - 2.8.14

### Added

- Add asset connector mapping files for Okta device and user assets

## 2025-02-09 - 2.8.13

### Changed

- Upgrade sekoia-automation-sdk to 1.22.2
- Upgrade AssetConnector to Async

## 2026-01-29 - 2.8.12

### Changed

- Update asset connector name

## 2026-01-23 - 2.8.11

### Changed

- Update internals field inside arguments of Okta asset connectors

## 2026-01-22 - 2.8.10

### Changed

- Added internals field to Okta asset connectors

## 2025-12-15 - 2.8.9

### Changed

- Update user type detection to use Okta roles instead of userType profile field
- Add group privileges to user asset connector groups

## 2025-12-08 - 2.8.8

### Changed

- Add checkpoint from SDK

## 2025-12-01 - 2.8.7

### Changed

- Improve test coverage for user asset connector with comprehensive tests for new fields

## 2025-11-25 - 2.8.6

### Added

- Add additional user fields to asset connector (display_name, domain, uid_alt, type_id, type)

## 2025-11-25 - 2.8.5

### Added

- Fix the issue when work with SecretString

## 2025-11-12 - 2.8.4

### Added

- Add events cache to deduplicate events

## 2025-10-06 - 2.8.3

### Changed

- Update conf asset connector

## 2025-09-30 - 2.8.2

### Fixed

- Fix account validator

## 2025-09-16 - 2.8.1

### Changed

- Add user and device asset connectors

## 2024-05-28 - 2.8.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-02-13 - 2.7.1

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2023-11-22 - 2.6.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-07-25 - 2.4.1

### Changed

- Save the most recent date seen when an exception is raised in the loop
