# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-29 - 1.26.0

### Added

- Device asset connector: send the serial number in `device.hw_info.serial_number` and the cloud instance ID in `device.instance_uid`, left empty for a placeholder value (all devices are fetched again)
- Update `sekoia-automation-models` to 1.9.0

### Fixed

- Device asset connector: leave `device.uid_alt` empty for a placeholder serial number

## 2026-12-23 - 1.25.24

### Fixed

- Users asset connector: no longer send the email as `user.account.name` when the account has no login, the platform would read it as the user principal name of the account

## 2026-12-12 - 1.25.23

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 2026-12-02 - 1.25.22

### Fixed

- Asset connectors: retry pushes rejected by the rate limit (HTTP 429), honouring the
  `Retry-After` header (60 seconds when absent, at most 1 hour of waiting per batch)
- Users asset connector: the checkpoint is no longer advanced when a push failed or the
  connector stopped before every user was pushed

### Changed

- Upgrade sekoia-automation-sdk to 1.29.0
- Asset connectors: wait 1 second between two batch pushes by default (new `batch_push_interval` setting)
- Asset connectors: set the default frequency to 3 hours
- Asset connectors: when the field mapping changes, the checkpoint is reset and every asset is
  collected again, after a random delay of up to 3 hours

## 2026-11-24 - 1.25.21

### Fixed

- User assets: send the login of a user in `user.name`, the `samAccountName` of its Active Directory account, else its first email, else its display name, instead of always its display name
- User assets: send only an account SID in `user.account.uid`, never the objectGuid or the entity ID
- The checkpoint is renamed, so the next run fetches all the users again
- User assets: read the login, domain and SID from the Active Directory account of the user, not always from its first account
- Use sekoia-automation-models 1.7.0

## 2026-09-01 - 1.25.20

### Fixed

- Crowdstrike Falcon Devices asset connector: an interrupted collection cycle no longer
  strands the devices it had not reached. The checkpoint used to be advanced to the newest
  device as soon as the first batch was pushed, so any restart, API error or refused batch
  made every later cycle stop immediately and skip the rest of the inventory.
- Crowdstrike Falcon Devices asset connector: list devices through
  `/devices/queries/devices-scroll/v1`.

### Changed

- Crowdstrike Falcon Devices asset connector: host groups are resolved once per cycle
  instead of once per device, removing up to one API call per device (and the repeated
  403 warnings when the API client lacks the `Host groups: Read` scope).

## 2026-07-27 - 1.25.19

### Changed

- Fetch the host group details of a batch of devices in a single request, instead of one request per device
- Report only once per fetch cycle the failure to get the host group details, with the required API scope

### Fixed

- Report the errors returned by the CrowdStrike API when a request fails

## 2026-07-02 - 1.25.18

### Fixed

- Add intake_server to connector's manifests

## 2026-06-23 - 1.25.17

### Fixed

- Use a default connector configuration inheritance

## 2026-05-19 - 1.25.16

### Fixed

- Set EVENTS_LAG metric to zero when there are no events to forward

## 2026-05-15 - 1.25.15

### Fixed

- Prevent stream offset from regressing in cache when a batch with a lower offset is written after a higher one

## 2026-04-27 - 1.25.14

### Fixed

- Fix `Organization` model validation error when `service_provider` is `None` by using a fallback value `"Unknown"`

## 2026-04-14 - 1.25.13

### Changed

- Upgrade sekoia-automation-sdk to 1.22.5

## 2026-02-23 - 1.25.12

### Changed

- Update the yaml file for asset connector

## 2026-02-23 - 1.25.11

### Changed

- Upgrade sekoia-automation-sdk to 1.22.3

## 2026-02-11 - 1.25.10

### Added

- Add asset connector mapping files for CrowdStrike Falcon device and user assets

## 2025-02-09 - 1.25.9

### Changed

- Upgrade sekoia-automation-sdk to 1.22.2

## 2026-02-03 - 1.25.8

### Changed

- Update device asset connector

## 2026-02-03 - 1.25.7

### Changed

- Change user asset connector endpoint to use new identity api
- Reactivate user asset connector

## 2026-01-29 - 1.25.6

### Changed

- Update asset connector name

## 2026-01-23 - 1.25.5

### Changed

- Update internals field inside arguments of Crowdstrike Falcon asset connectors

## 2026-01-22 - 1.25.4

### Changed

- Added internals field to crowdstrike falcon asset connectors

## 2025-11-14 - 1.25.3

### Added

- Add environment variable `ACTIVATE_VERTICLES_COLLECTION` to control verticles collection (defaults to "false" for disabled)

## 2025-09-02 - 1.25.2

### Changed

- Fix account validator

## 2025-09-02 - 1.25.1

### Changed

- Update connector

## 2025-09-02 - 1.25.0

### Changed

- Update device asset connector title
- Deactivate user asset connector temporary

## 2025-10-06 - 1.24.2

### Changed

- Update conf asset connector

## 2025-09-30 - 1.24.1

### Changed

- Update user asset connector title

## 2025-09-29 - 1.24.0

### Added

- Add for the first time the user asset connector

## 2025-09-19 - 1.23.1

### Fixed

- Fix Verticles client

## 2025-09-04 - 1.23.0

### Changed

- New oauth2.0 client for threatgraph api

## 2025-07-01 - 1.22.1

### Changed

- Changed logging level to warning when unable to refresh stream

## 2024-10-24 - 1.22.0

### Added

- Support of alerts add comment and update status actions

## 2024-10-11 - 1.21.0

### Added

- Support of Alert API

## 2024-09-05 - 1.20.0

### Added

- Support of host isolate and deisolate actions

## 2024-08-26 - 1.19.4

### Fixed

- Prevent event collect failure if the verticles collector authentication fails

## 2024-07-23 - 1.19.3

### Fixed

- Change the way the refresh interval is calculated to keep the datafeed active

## 2024-07-22 - 1.19.2

### Changed

- Log on refresh url errors

## 2024-05-28 - 1.19.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-03-18 - 1.18.1

### Fixed

- Change the way to paginate CrowdStrike responses
- Add intermediate steps when deleting indicators

## 2024-03-17 - 1.18.0

### Added

- Add method to remove expired indicators
- Add method to remove old indicators

## 2024-02-21 - 1.17.4

### Added

- Add some logs for http response

## 2024-02-13 - 1.17.3

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2024-02-12 - 1.17.2

### Fixed

- Add timer thread to EventStreamReader


## 2024-01-19 - 1.16.1

### Fixed

- Change the way to handle graceful shutdown
- Change the way to consume events in the queue

## 2024-01-05 - 1.15.3

### Fixed

- Catch errors in the event forwarder

## 2023-12-15 - 1.15.2

### Fixed

- Add a ratelimiter for the authentication requests

## 2023-12-05 - 1.15.1

### Fixed

- Fixed default refresh time
- Fixed bug with an exception propagation

## 2023-11-22 - 1.15.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-11-08 - 1.14.3

### Fixed

- fix metrics

## 2023-10-31 - 1.14.2

### Changed

- Revert changes of user-agent to interact with intake
- Add additional user-agent to work with api

## 2023-10-31 - 1.14.1

### Changed

- Update connector to use new format of user-agent when push to intake

## 2023-09-07 - 1.12.1

### Changed

- Catch any exception at the root level and log them
