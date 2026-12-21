# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.1.2

### Changed

- Replace orjson with meteorjson and update sekoia-automation-sdk to 1.30.0 (orjson has unpatched vulnerabilities)
- Update requests-ratelimiter to 0.7
- Require Python 3.11, as the SDK does

## 2024-07-08 - 1.1.1

### Fixed

- Fix the precision of timestamp (in milliseconds)

## 2024-05-28 - 1.1.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-04-22 - 1.0.2

### Changed

- Remove the beta flag from the connector

## 2024-03-01 - 1.0.1

### Fixed

- change the way to compute the detection endpoint
