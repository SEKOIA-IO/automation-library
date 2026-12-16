# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.8.3

### Changed

- Replace orjson with meteorjson and update sekoia-automation-sdk to 1.30.0 (orjson has unpatched vulnerabilities)

## 2025-11-25 - 1.8.2

### Fixed

- Fix checkpoint handling when events have future timestamps by capping to current time

## 2024-05-31 - 1.8.1

### Fixed

- Fix the way to compute the lag on events, when no events were fetched from the API

## 2024-05-28 - 1.8.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-04-24 - 1.7.2

### Changed

- Remove the beta flag from the connector

## 2024-02-13 - 1.7.1

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2023-11-22 - 1.6.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-07-12 - 1.2.1

### Changed

- change the flag from alpha to beta
