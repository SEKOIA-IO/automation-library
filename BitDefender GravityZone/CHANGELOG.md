# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## [1.0.8] - 2026-12-14

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`, and move the models to pydantic 2

## [1.0.7] - 2026-09-30 

### Fixed

- Prevent `api_key` from being displayed in clear text in the platform account, by declaring it in `configuration.secrets` in the manifest

## [1.0.6] - 2025-08-26

### Fixed

- Change the identifier of the automation module

## [1.0.5] - 2025-08-11 

### Fixed

- Change key name to correspond with the API
  
## [1.0.4] - 2025-08-11

### Fixed

- Resolve minor bugs affecting stability
