# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-24 - 1.25.0

### Added

- Device asset connector: send the serial number in `device.hw_info.serial_number`, left empty for a placeholder value, and declare the mapped fields so a mapping change fetches every agent again
- Fetch every agent again once, so the agents already collected get their serial number
- Update `sekoia-automation-models` to 1.9.0

### Fixed

- Device asset connector: keep the checkpoint when a page of agents cannot be fetched, so the missing agents are fetched on the next cycle
- Device asset connector: move the checkpoint only once every batch of the cycle is accepted, so the agents of a refused batch are sent again

## 2026-12-23 - 1.24.1

### Changed

- Update Python dependencies (incl. `sekoia-automation-sdk` 1.32.1)

## 2026-12-15 - 1.24.0

### Added

- Add support for Fission execution engine.

### Changed

- Migrate module packaging from Poetry to uv (with ruff and mypy).
- Upgrade to Python 3.14.
- Remove unused dependencies.
- Declare the dependencies imported directly by the module.
- Upgrade protobuf to 6.x, as protobuf 4.x does not support Python 3.14.

### Fixed

- Fix the code style issues reported by ruff.
- Update typing to make Mypy happy.
- Fix the start of the Singularity connectors on Python 3.14, which no longer creates an event loop implicitly.

## 2026-12-14 - 1.23.5

### Changed

- Update `sekoia-automation-sdk` to 1.30.0, which replaces `orjson` with `meteorjson`, and move the models to pydantic 2
- Implement the checkpoint reset the new SDK requires in the device asset connector. The field mapping change detection stays off, so deploying this version does not re-fetch every asset

## 2026-09-30 - 1.23.4

### Fixed

- Fix generated malware archive passwords so they only use the special characters preserved by SentinelOne's `threats/fetch-file` endpoint

## 2026-09-14 - 1.23.3

### Changed

- Fetch threats through the management library's `threats.get` service instead of a raw `client.get` call

### Fixed

- Fix threat event duplication by reading `createdAt` from the nested `threatInfo` field so the checkpoint offset advances correctly on the v2.1 threats API

## 2026-09-04 - 1.23.2

### Fixed

- Fix device asset connector: stop assigning the device `modelName` to `device.vendor_name`; `vendor_name` must represent the device hardware vendor, not the model

## 2026-07-29 - 1.23.1

### Fixed

- Fix event duplication after unexpected pod restart by persisting the events cache to disk after each pagination page instead of only on clean shutdown

## 2026-03-20 - 1.23.0

### Added

- Add action to add hash to the Blocklist
- Add action to remove hash from the Blocklist

### Changed

- Updated dependencies

## 2026-04-10 - 1.22.1

### Fixed

- Fix field mappings in `device_mapping.yml` to align with the actual OCSF models

## 2026-03-12 - 1.22.0

### Added

- Add risk level determination based on infection state and active threats to device asset connector
- Add organization data from SentinelOne account to device asset connector
- Add domain enrichment to device asset connector

### Changed

- Update sekoia-automation-library SDK dependency to ^1.22.4

### Fixed

- Fix device type mapping for laptop (now correctly mapped to desktop) and tablet (now correctly mapped to mobile)

## 2026-02-20 - 1.21.8

### Fixed

- Fix device asset boot_time field to use float timestamp instead of integer
- Fix device asset vendor_name to use actual model name from agent data instead of hardcoded value

## 2026-02-11 - 1.21.7

### Added

- Add asset connector mapping files for SentinelOne device assets

## 2025-02-09 - 1.21.6

### Changed

- Upgrade sekoia-automation-sdk to 1.22.2

## 2026-01-21 - 1.21.5

### Fixed

- Allow nullable values in proxyStates and containerizedWorkloadCounts fields in the SentinelOne data model to prevent validation errors
## 2026-01-29 - 1.21.4

### Changed

- Update asset connector name
## 2026-01-23 - 1.21.3

### Changed

- Update internals field inside arguments of SentinelOne asset connectors

## 2026-01-22 - 1.21.2

### Changed

- Added internals field to SentinelOne asset connectors


## 2024-12-22 - 1.21.1

### Fixed

- Update cachetools dependency to version 6.2.3 to resolve compatibility issue with sekoia-automation-sdk

## 2025-10-28 - 1.21.0

### Changed

- Fix issue with account validator registration

## 2025-10-28 - 1.20.16

### Changed

- Add asset connector for SentinelOne device and Account validator

## 2025-09-19 - 1.20.15

### Changed

- Release of create IoCs action from Beta

## 2025-09-05 - 1.20.14

### Fixed

- Fix the description of the hostname parameter in the module configuration

## 2025-09-04 - 1.20.13

### Fixed

- Clean the hostname to remove protocol scheme and url path, in the module configuration

## 2025-08-28 - 1.20.12

### Fixed

- Fix the module configuration to force the hostname to be without https://

## 2025-07-17 - 1.20.11

### Fixed

- Fix metrics

## 2025-07-17 - 1.20.10

### Fixed

- Fix event lag for the case when 0 events received

## 2025-07-04 - 1.20.9

### Changed

- Update cache size for connector to 10000

## 2025-05-30 - 1.20.8

### Changed

- Split checkpoints by consumer type

## 2025-05-26 - 1.20.7

### Changed

- Allow to define the number of activities and threats to fetch per request

## 2025-05-14 - 1.20.6

### Fixed

- Improve error handling in the connector

## 2025-05-05 - 1.20.5

### Fixed

- Fix small typo on the name

## 2025-05-05 - 1.20.4

### Fixed

- Fix the new verdict problem

## 2025-01-10 - 1.20.3

### Fixed

- Fix caching problem

## 2025-03-03 - 1.20.2

### Fixed

- Fix sentinelone action uppercase arguments problem


## 2025-01-10 - 1.20.1

### Fixed

- Fix for singularity connector for iteration through correct list of items

## 2025-01-07 - 1.20.0

### Changed

- Update the SentinelOne Singularity connector to fetch detailed alerts

## 2024-12-06 - 1.19.10

### Added

- Add the new configuration part in sentinelOne action

## 2024-12-16 - 1.19.9

### Changed

- discard already collected alerts in the singularity connector

### Fixed

- Fix the start_time parameter into milliseconds in the singularity connector

## 2024-12-13 - 1.19.8

### Fixed

- Fix the pagination system in the SentinelOne Singularity connector

## 2024-12-10 - 1.19.7

### Changed

- Handle the timeout exception


## 2024-12-10 - 1.19.6

### Fixed

- Fix the product name in the SentineOne Identity connector

## 2024-12-04 - 1.19.5

### Fixed

- Set hostname and api_token as required in the module configuration

## 2024-12-04 - 1.19.4

### Fixed

- Fix the declaration of the create IoCs action

## 2024-12-04 - 1.19.3

### Fixed

- Fix the metrics

## 2024-12-03 - 1.19.2

### Fixed

- Fix the startDateTime parameter

## 2024-12-03 - 1.19.1

### Fixed

- Fix the way to compute the address of the tenant in the SentinelOne Singularity Identity connector

## 2024-11-30 - 1.19.0

### Added

- Support for SentinelOne Singularity Identity

## 2024-11-28 - 1.18.7

### Added

- Add the account ids to required fields in create iocs actions


## 2024-11-28 - 1.18.6

### Fixed

- Fix the result problem in create iocs action

## 2024-09-23 - 1.18.5

### Added

- Add Beta flag to new actions

## 2024-09-19 - 1.18.4

### Added

- Add source to data sent

## 2024-09-19 - 1.18.3

### Fixed

- Fix Ioc type problem

## 2024-09-18 - 1.18.2

### Fixed

- Fix create_iocs type problem

## 2024-09-18 - 1.18.1

### Changed

- Update analyst_verdict variable

## 2024-09-06 - 1.18.0

### Added

- Add some new actions to sentinelone

## 2024-08-27 - 1.17.6

### Changed

- Change the name of the triggers

## 2024-08-27 - 1.17.5

### Changed

- Change the name of the connectors

## 2024-08-26 - 1.17.4

### Fixed

- handle threats as a dictionary, instead of an object
- declare batch_duration variable

## 2024-08-08 - 1.17.3

### Changed

- filter events to discard already collected ones

## 2024-08-07 - 1.17.2

### Changed

- externalize the method to get the most recent date seen from the events

### Fixed

- fix the interactions with the context to be thread-safe
- use the most recent date seen when query new events

## 2024-08-06 - 1.17.1

### Changed

- Change the way to log messages from the connector

### Fixed

- Handle when an exception occurs during the collect of events

## 2024-07-30 - 1.17.0

### Added

- Added connector for SentinelOne logs

## 2024-05-28 - 1.16.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-03-14 - 1.15.3

### Changed

- Upgrade the SentinelOne logo

## 2024-01-26 - 1.15.0

### Changed

- Fix tenacity loop not handling the case where the query is still running.
- Fix tenacity loop retrying even if the query is failed or in error.
- Update DeepVisibilityEvent pydantic basemodel according to DeepVisibility documentation and tests.

## 2023-12-14 - 1.14.1

### Changed

- Upgrade dependencies

## 2023-11-22 - 1.14.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1
