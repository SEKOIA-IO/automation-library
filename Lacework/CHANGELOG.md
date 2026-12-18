# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.2.4

### Changed

- Replace orjson with meteorjson and update sekoia-automation-sdk to 1.30.0 (orjson has unpatched vulnerabilities)
- Update requests-ratelimiter to 0.7
- Require Python 3.11, as the SDK does

## 2024-06-24 - 1.2.3

### Fixed

- Fix the way to compute the lag on events, when no events were fetched from the API (bis)

## 2024-06-06 - 1.2.2

### Fixed

- Fix the way to compute the lag on events, when no events were fetched from the API

## 2024-05-31 - 1.2.1

### Fixed

- Change the way how the connector push events to the platform

## 2024-05-30 - 1.2.0

### Changed

- Change the way how the connector is handling events

## 2024-05-28 - 1.1.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-04-24 - 1.0.3

### Changed

- Remove the beta flag from the connector

## 2024-03-13 - 1.0.2

### Changed

- Fix on pagination

## 2024-03-06 - 1.0.1

### Changed

- Addition of timezone in timestamp

## 2024-02-23 - 1.0.0

### Added

- First time to add the Lacework connector with query
