# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.5.1

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`, and move the module configuration and action arguments to pydantic 2

## 2026-04-24 - 1.5.0

### Added

- Add `public` argument to the "Comment Issue" action to post public comments on Jira

## 2025-12-17 - 1.4.1

### Fixed

- Fix return from list to dict

## 2025-12-01 - 1.4.0

### Added

- Add action to get issue
- Add action to search issues

## 2025-01-06 - 1.3.0

### Changed

- Add details to error message in case of Jira API error

## 2024-05-28 - 1.2.0

### Changed

- Upgrade sekoia-automation-sdk

## 2023-11-22 - 1.1.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-10-24 - 1.0.0

### Added

- Initial version of the module
