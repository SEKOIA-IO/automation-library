# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.3.1

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`, and move the models to pydantic 2
- Implement the checkpoint reset the new SDK requires in the device asset connector. The field mapping change detection stays off, so deploying this version does not re-fetch every asset

## 2026-12-01 - 1.3.0

### Added

- Add the on-premise execution mode to the Nozomi device asset connector. An interrupted run resumes from the last pushed batch, and transient Sekoia.io errors (408, 429, 5xx) are retried
- Add the `verify_certificate` option to accept the self-signed certificate of a Guardian or CMC

### Changed

- Make the module configuration descriptions product-neutral (Vantage, Guardian or CMC)

## 2026-10-30 - 1.2.2

### Fixed

- Send the asset name as hostname only when the asset management API accepts it, split into `hostname` and `domain` when fully qualified; never fall back on the asset id. Skip an asset without usable hostname

## 2026-10-21 - 1.2.1

### Added

- Add explicit maximum thresholds for Nozomi Vantage and Nozomi Device Assets batch/chunk sizes in connector schemas, and enforce Vantage chunk size limits in runtime configuration.

### Fixed

- Enable the account validation in the manifest (`supports_validation`)
- Report the cause of account validation failures (client/server error, timeout, network error)

## 2026-09-16 - 1.2.0

### Added

- Add Nozomi device asset connector that fetches Guardian/CMC assets (`query=assets`) and maps them to the OCSF Device inventory model, using `created_at` for time-based filtering and checkpointing
- Add an account validator that verifies Nozomi Networks credentials via API sign-in

## 2026-02-11 - 1.1.1

### Added

- Add headers to identify the application when calling the API

## 2025-12-09 - 1.1.0

### Added

- Add more fields to the result event.

## 2025-06-10 - 1.0.0

### Added

- Add support for Nozomi Vantage.
