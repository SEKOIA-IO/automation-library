# Changelog
All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-12 - 1.1.3

### Changed

- Update `sekoia-automation-sdk` to 1.30.0

## 2026-10-26 - 1.1.2

### Fixed

- Persist the ATP connector checkpoint so a restart no longer re-collects up to `max_historical_days` of events
- Move the ATP connector checkpoint to the most recent `created` date of the forwarded events, only once they are forwarded, and skip events already forwarded at the checkpoint boundary
- Reject a `max_historical_days` lower than 1 in the ATP connector configuration and document the parameter

## 2026-07-30 - 1.1.1

### Changed

- Pin Docker base image to `python:3.14-bookworm` for reproducible runtime builds.

## 2026-07-23 - 1.1.0

### Changed

- Migrated module from Poetry to uv

## 2026-02-18 - 1.0.1

### Fixed

- Fix identifiers

## 2025-12-12 - 1.0.0

### Added 

- `UstaAtpConnector` added to fetch account takeover prevention events from USTA platform. 

### Changed

- Refactor the module
