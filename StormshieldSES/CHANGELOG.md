# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.0.2

### Changed

- Replace orjson with meteorjson and update sekoia-automation-sdk to 1.30.0 (orjson has unpatched vulnerabilities)
- Update requests-ratelimiter to 0.7
- Log the request error when retries are exhausted (the SDK removed `log_timeout_error`)
- Require Python 3.11, as the SDK does

## 2025-02-20 - 1.0.1

### Changed

- Add an option to disable the verification of the TLS server certificate
- Change the way to handle errors from the API

## 2024-12-17 - 1.0.0

### Added

- Add for the first version
