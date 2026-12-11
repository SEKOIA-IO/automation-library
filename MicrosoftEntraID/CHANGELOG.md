# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.12.1] - 2026-12-11

### Fixed

- Microsoft Entra ID GraphAPI connector: stop failing with "HTTP transport has already been closed" each time the
  access token expires. kiota closed the credential after every token request, which closed its HTTP transport and
  made the next token refresh fail. The credential is now closed only when the Graph client is closed
- Microsoft Entra ID GraphAPI connector: report transient Graph network errors (timeouts, connection errors, HTTP/2
  connection terminated by Graph) as warnings and reset the Graph client. They are reported as errors from the third
  consecutive failure, unless another error or a successful poll happened in between
- Microsoft Entra ID GraphAPI connector: add the exception type to the logged errors, and keep polling when the reset
  of the Graph client fails
- Account validator: close the Graph client once the permission checks are done

## [2.12.0] - 2026-12-11

### Changed

- Packaging:
  - migrate the module from Poetry to uv, with mise tasks, and run it on Python 3.14 (the account validator and the Graph API connector now create their event loop, which Python 3.14 no longer does implicitly)
  - refresh the dependencies (`pydantic` is no longer pinned to 2.10, which does not support Python 3.14) and declare the ones imported directly by the module
  - upgrade `cachetools` to 8, `httpx` to 0.29 and `sentry-sdk` to 3
  - lint and format the code with ruff instead of black, isort and flake8
  - migrate the results models of Get User and Get SignIns from `pydantic.v1`, not supported on Python 3.14, to Pydantic v2
- Code organization:
  - move the `azure_ad` and `graph_api` packages into a `microsoft_entra_id_modules` package
  - create the Microsoft Graph clients authenticated with the client secret in a single place (`graph_client.py`), shared by the actions, the connectors and the account validator
  - one Python file per action, named after its JSON descriptor (`actions/action_<name>.py` for `action_<name>.json`); the module configuration moves to `module.py`
  - organize the tests like the package: one test file per source file
  - cover the whole package with the unit tests (100% of lines and branches, now enforced)
  - build the Microsoft Graph requests of the actions with the generic `RequestConfiguration` and the query parameters of their own endpoint, instead of the deprecated configuration classes of the messages endpoint

### Fixed

- Upgrade `sekoia-automation-sdk` to `1.29.1` so that the checkpoints and caches stored in the same file no longer overwrite each other, which could make the connector collect already forwarded events again after a restart

## [2.11.1] - 2026-11-30

### Added

- `batch_push_interval` configuration of the user asset connector: delay in seconds between two
  batch pushes, to stay under the asset management API rate limit. 10 seconds by default, also
  for the configurations saved before this field existed.

### Changed

- User assets: send the account SID in `user.account.uid`, the on-premises SID (`onPremisesSecurityIdentifier`) when the user is synced from Active Directory, else the cloud SID (`securityIdentifier`), and leave it unset when Microsoft Entra ID has none
- User assets: leave `email_addr` unset when the user has no mail, instead of sending `Unknown`
- The field mapping changes, so the next run fetches all the users again
- Bump `sekoia-automation-sdk` to `^1.29.0` and `sekoia-automation-models` to `^1.7.0`

## [2.11.0] - 2026-11-19

### Added

- `refresh_users_per_cycle` configuration of the user asset connector: number of already
  collected users re-fetched per run, 0 to disable the refresh.

### Changed

- Bump `sekoia-automation-sdk` to `^1.27.2`, which checks the outcome of each asset push
  and logs whether the assets were ingested.

### Fixed

- Re-fetch already collected users, a slice per run and oldest first, so that changes to
  their account status, groups, admin roles, MFA or profile reach the asset inventory.
  `createdDateTime` never changes, so the incremental query alone never saw them again.
  A full pass over the inventory starts at most once per `frequency`, and users without a
  creation date are re-fetched at the start of each pass.
- A new user lost because its push failed is now picked up by the next refresh pass.
- Stop skipping users created in the same second as the last one collected. The checkpoint
  is now the exact creation date of that user, and the users already collected at that date
  are skipped by id instead of by a one second offset.
- Skip and log a user whose groups, admin roles or MFA Graph refuses to read (403, 404)
  instead of aborting the run, which retried the same user in a loop. Other Graph errors
  stop the refresh at that user without dropping the new users of the run, and a refresh
  whose push failed waits for the next run.

## [2.10.31] - 2026-11-18

### Changed

- Reset User Password [DEPRECATED]: when a client secret is configured, authenticate the application as a confidential client in the delegated username/password flow, so that "Allow public client flows" is no longer required on the app registration. The token remains a delegated token. Without client secret, the previous public client flow is kept. If "Allow public client flows" was enabled to work around `AADSTS7000218`, make sure the configured client secret is valid, otherwise the action now fails with `AADSTS7000215`
- Reset User Password [DEPRECATED]: report authentication errors (AADSTS codes) explicitly

### Fixed

- Fix the misleading validation message of the Reset User Password [DEPRECATED] action

## [2.10.30] - 2026-11-17

### Fixed

- Support both user IDs and userPrincipalNames (UPNs) in the Get SignIns Id field.

## [2.10.29] - 2026-08-25

### Changed

- Set default frequency to 86400s (1 day) and minimum to 10800s (3 hours) in user asset connector

## [2.10.28] - 2026-08-25

### Changed

- Add again `created_date_time` → `time` field mapping from `EntraIDAssetConnector.get_mapped_fields` to activate the reset checkpoint feature for this asset connector.

## [2.10.27] - 2026-08-25

### Changed

- Remove `created_date_time` → `time` field mapping from `EntraIDAssetConnector.get_mapped_fields`

## [2.10.26] - 2026-07-27

### Added

- Implement `get_mapped_fields` and `reset_checkpoint` abstract methods on `EntraIDAssetConnector` to support automatic checkpoint reset on field mapping changes

## [2.10.25] - 2026-07-29

### Fixed

- Update the capability of the user asset connector

## [2.10.24] - 2026-07-08

### Fixed

- Reset the Microsoft Graph client when timeout-related exceptions occur in the asset connector loop
- Add a regression test for Graph `PoolTimeout` handling and client reset behavior


## [2.10.23] - 2026-06-16

### Fixed

- Fix Account validator to check all permissions needed for the asset connector

## [2.10.22] - 2026-05-21

### Fixed

- Fix checkpoint for sign-in events

## [2.10.21] - 2026-05-05

### Fixed

- Fix HTTP transport resource leak in `EntraIDAssetConnector` by persisting `ClientSecretCredential` and closing it after each run

## [2.10.20] - 2026-04-21

### Changed

- Update the sekoia-automation-sdk dependency to version 1.22.5

## [2.10.19] - 2026-03-29

### Changed

- Update fields yaml file for asset connector

## [2.10.18] - 2026-03-13

### Added

- Add `uid_alt` (on-premises SAM account name) and `last_time_password_change` fields to the asset connector user mapping, leveraging new SDK fields

### Fixed

- Fix `user_mapping.yml` to match actual OCSF SDK model fields and real implementation values (account type, enrichment names, removed non-existent fields)

## [2.10.17] - 2026-02-20

### Changed

- Update sekoia-automation-sdk dependency to version 1.22.3
- Update black dependency to version 26.1.0

## [2.10.16] - 2026-02-23

### Changed

- Update field descriptions for "Reset User Password" actions

## [2.10.15] - 2026-02-11

### Added

- Add asset connector mapping files for Microsoft Entra ID user assets

## [2.10.14] - 2026-02-09

### Fixed

- Fix typo in the User Reset Password action manifest

## [2.10.13] - 2026-02-09

### Added

- New action in order to reset user password

### Changed

- Deprecate the old action to reset user password

## [2.10.12] - 2026-02-06

### Fixed

- Fix code formatting and linting issues
- Refactor asset connector implementation

## [2.10.11] - 2026-02-06

### Changed

- Migrate EntraID asset connector from synchronous to asynchronous implementation
- Update sekoia-automation-sdk dependency to version 1.21.3

## [2.10.10] - 2026-01-29

### Changed

- Update asset connector name

## [2.10.9] - 2026-01-23

### Changed

- Update internals field inside arguments of Entra ID asset connector

## [2.10.8] - 2026-01-22

### Changed

- Added internals field to Microsoft Entra ID asset connectors

## [2.10.7] - 2026-01-14

### Fixed

- Specify scopes when work with reset password action

## [2.10.6] - 2025-12-11

### Added

- Add organization (org) field to user assets connector, mapping company name and office location from Microsoft Entra ID
- Fix admin roles fetching in user assets connector

## [2.10.5] - 2025-11-12

### Fixed

- Fix asset loop issues in Entra ID module (issue #1059)

## [2.10.4] - 2025-10-31

### Fixed

- Fix account validator configuration access to use typed attributes

## [2.10.3] - 2025-10-30

### Fixed

- Fix the problem of early closed async loop

## [2.10.2] - 2025-10-20

### Fixed

- Fix asset connector

## [2.10.1] - 2025-10-20

### Fixed

- Fix incorrect field id for object id in "Delete App" action
- Fix incorrect description for the id field in "Revoke Sign in" action

## [2.10.0] - 2025-10-10

### Added

- Microsoft Entra ID Graph Api Connector
## [2.9.2] - 2025-10-06

### Changed

- Update conf asset connector

## [2.9.1] - 2025-09-19

### Fixed

- Update Sekoia SDK and Asset configuration

## [2.9.0] - 2025-09-19

### Fixed

- Fix async loop

## [2.8.9] - 2025-09-19

### Fixed

- Fix json configuration

## [2.8.8] - 2025-09-19

### Fixed

- Fix log error and add module AzureADConfiguration

## [2.8.7] - 2025-09-19

### Fixed

- Add some logs and change the title for asset connector

## [2.8.6] - 2025-09-16

### Fixed

- Add asset connectors

## [2.8.5] - 2024-10-15

### Fixed

- Get user action

## [2.8.4] - 2024-09-25

### Fixed

- Change result to dict

## [2.8.3] - 2024-09-25

### Fixed

- Fix results json ( Add items to results )

## [2.8.2] - 2024-09-25

### Fixed

- Fix results json type

## [2.8.1] - 2024-09-24

### Fixed

- Fix user authentification action

## [2.8.0] - 2024-05-28

### Changed

- Upgrade sekoia-automation-sdk

## [2.7.0] - 2023-11-28

### Changed

- Change the name of the module to Microsoft Entra ID

### Fixed

- Remove credentials from required fields (as the module support OAUTH2.0 and delegated account authentication)

## [2.6.0] - 2023-11-22

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## [2.5.3] - 2023-11-03

### Changed

- Some fixes in classes after testing

## [2.5.2] - 2023-11-02

### Added

- Add a class for async actions

## [2.5.0] - 2023-10-31

### Changed

- Add 3 actions : Delete app, Revoke sign in, Reset password
- Update 5 actions : Disable User, Enable user, Get sign in, Get User, Get User authentication methods
