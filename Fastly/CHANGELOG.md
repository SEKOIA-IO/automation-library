# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.0.3

### Changed

- Replace orjson with meteorjson and update sekoia-automation-sdk to 1.30.0 (orjson has unpatched vulnerabilities)
- Update requests-ratelimiter to 0.7
- Require Python 3.11, as the SDK does

## 2024-06-06 - 1.0.2

### Fixed

- Fix the way to compute the lag on events, when no events were fetched from the API

## 2024-05-30 - 1.0.1

### Fixed

- Fix the way to compute the lag on events, when no events were fetched from the API

## 2024-05-28 - 1.0.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-03-01 - 0.2.0

### Added

- Add connector for Fastly WAF Audit logs

## 2024-02-13 - 0.1.2

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2024-02-08 - 0.1.1

### Changed

- Add beta flag to the connector
- Update the description and the name of the connector

## 2024-01-10 - 0.1.0

### Added

- initial version of the connector
