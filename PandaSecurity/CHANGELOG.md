# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.23.2

### Changed

- Replace orjson with meteorjson and update sekoia-automation-sdk to 1.30.0 (orjson has unpatched vulnerabilities)
- Require Python 3.11, as the SDK does

## 2024-10-08 - 1.23.1

### Changed

- Add the content of response when getting an error from the API

## 2024-05-28 - 1.23.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-02-13 - 1.22.1

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2023-11-23 - 1.22.0

### Added

- Collecting events lag metric

## 2023-11-22 - 1.21.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1
