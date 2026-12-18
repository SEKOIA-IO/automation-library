# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.4.2

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`, and move the module configuration to pydantic 2

## 2026-02-19 - 1.4.1

### Fixed

- Add the ability to set the timeout on GraphQL queries

## 2026-02-04 - 1.4.0

### Added

- Add Wiz Threat Detections connector

## 2025-09-05 - 1.3.2

### Changed

- Set event type filter explicitly

## 2025-02-18 - 1.3.1

### Added

- Wiz stops connectors for 401 and 403 errors

## 2025-02-18 - 1.3.0

### Added

- Wiz Audit Logs Connector

## 2025-02-13 - 1.2.0

### Changed

- Add Wiz Vulnerability Findings Connector

## 2025-02-07 - 1.1.4

### Fixed

- Cleanup

## 2025-02-07 - 1.1.3

### Fixed

- Add cache to avoid duplicates

## 2025-02-06 - 1.1.2

### Fixed

- Prom namespace and labels change

## 2025-02-06 - 1.1.1

### Fixed

- Metric events lag configuration
