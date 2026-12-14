# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.0.5

### Changed

- Replace orjson with meteorjson and update sekoia-automation-sdk to 1.30.0 (orjson has unpatched vulnerabilities)
- Update requests-ratelimiter to 0.7
- Require Python 3.11, as the SDK does

## 2025-08-12 - 1.0.4

### Changed

- Replace the previous Zscaler client by an API Client and the authentication mechanism

## 2025-08-06 - 1.0.3

### Fixed

- Fixed action for applying changes

## 2025-07-10 - 1.0.2

### Added

- Added field to block/unblock multiple IoCs

## 2025-03-27 - 1.0.1

### Fixed

- Fixed logging for authorization errors 

## 2024-05-28 - 1.0.0

### Changed

- Upgrade sekoia-automation-sdk
