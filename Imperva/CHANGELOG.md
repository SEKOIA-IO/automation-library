# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-14 - 1.21.7

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`, and move the models to pydantic 2

## 2026-07-02 - 1.21.6

### Fixed

- Add intake_server to connector's manifests

## 2026-06-08 - 1.21.5

### Fixed

- Revert the renaming of the `private` field to `private_key_pem`, in order to avoid breaking existing configuration.

## 2026-06-08 - 1.21.4

### Changed

- Rename the `private` field to `private_key_pem` in the encryption keys configuration to better reflect its purpose (RSA private key in PEM format)

## 2025-10-28 - 1.21.3

### Changed

- Extend the timeout of a task to 1 hour

### Fixed

- Handle any exception in the main loop

## 2025-10-28 - 1.21.2

### Fixed

- Remove the maximum capacity of deque

## 2025-10-24 - 1.21.1

### Fixed

- Remove padding bytes from the decrypted data

## 2025-10-14 - 1.21.0

### Changed

- Rewrite module to Intake v2

## 2024-05-28 - 1.20.0

### Changed

- Upgrade sekoia-automation-sdk

## 2023-11-22 - 1.18.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1
