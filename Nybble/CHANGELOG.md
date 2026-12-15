# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.0.3

### Changed

- Replace orjson with meteorjson and update sekoia-automation-sdk to 1.30.0 (orjson has unpatched vulnerabilities)
- Build the NHub connector URL from the configured URL without a double slash (pydantic 2 adds a trailing slash to URLs)
- Require Python 3.11, as the SDK does

## 2024-06-19 - 1.0.2

### Fixed

- Fixing empty json during alert sending in some specific cases

## 2024-06-18 - 1.0.1

### Fixed

- Fixing issue when field given in rule is not part of the event (optional)

## 2024-05-02 - 1.0.0

### Added

- Create the Nybble module and add the action to send Alert to Nybble SaaS platform