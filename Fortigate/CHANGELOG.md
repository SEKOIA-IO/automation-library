# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-23 - 1.33.1

### Changed

- Update Python dependencies (incl. `sekoia-automation-sdk` 1.32.1)

## 2026-12-16 - 1.33.0

### Added

- Return the outcome on each firewall in the results of the actions `Post Fortigate IP Address`, `Post Fortigate FQDN Address` and `Disable Fortigate local user account`

### Fixed

- Fail these actions when they fail on all the firewalls, instead of reporting a success
- Log the failures of these actions with their category (e.g. `not_found`, `authentication`, `timeout`) and HTTP status, without the API keys
- Fail these actions when no firewall is configured in the module
- Count a firewall as failed when it reports an error in the body of a response with a successful HTTP status
- Encode the name of the local user account in the request URL, and reject the names that would target no account (empty, `.` and `..`)

## 2026-12-15 - 1.32.2

### Changed

- Update `sekoia-automation-sdk` to 1.30.1

## 2026-12-12 - 1.32.1

### Changed

- Update `sekoia-automation-sdk` to 1.30.0

## 2026-12-04 - 1.32.0

### Added

- Add support for Fission execution engine.

### Changed

- Migrate module packaging from Poetry to uv (with ruff and mypy).
- Upgrade to Python 3.14.
- Declare the dependencies imported directly by the module.
- Upgrade sekoia-automation-sdk to 1.29.0.

## 2026-07-15 - 1.31.0

### Added

- Added a configuration parameter to control TLS certificate verification for all Fortigate actions

## 2025-12-24 - 1.30.0

### Added

- Added action fortigate_disable_local_user

## 2025-04-07 - 1.29.1

### Fixed

- Fix the output of the `Add new Address group to a Fortigate firewall` action

## 2024-05-28 - 1.29.0

### Added

- Added VDOM as a parameter

## 2024-05-28 - 1.28.0

### Changed

- Upgrade sekoia-automation-sdk

## 2023-11-22 - 1.27.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1
