# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-09 - 1.8.0

### Added

- Collect the group and standalone managed service accounts (gMSA, sMSA) as service accounts

### Changed

- Bump `sekoia-automation-sdk` to `^1.29.1` and `sekoia-automation-models` to `^1.8.0`, and move the module models to Pydantic v2
- Read and send every user again once, so existing users get the new type. With the action on a directory that refuses to sort the users, the whole directory must be read within one run before the checkpoint moves

### Fixed

- Keep the user type (User or Admin) of a user whose name ends with `$`, instead of the System type. The account of a domain trust stays a System account

## 2026-11-25 - 1.7.0

### Changed

- Send the login (sAMAccountName) as the user name, and the display name as full name, so a user meets the account seen in events
- Send the DNS domain of a user instead of its distinguished name
- Leave out a missing value instead of sending "Unknown"; a user without a SID takes its objectGUID as identifier, a user with neither or without any name is skipped
- Read and send every user again once, so existing users get the new mapping

## 2026-11-09 - 1.6.6

### Fixed

- Reject an invalid base DN with a clear error that gives the reason, and suggests the DC= form for a domain name, in the cloud connector and in the on-premise synchronization
- Show an example of base DN in the user assets connector configuration
- Skip the search references Active Directory returns when the base DN is the domain root, instead of stopping the synchronization on them

## 2026-11-03 - 1.6.5

### Fixed

- Add feature flags with empty list

## 2026-11-03 - 1.6.4

### Fixed

- Front issue: delete the `reveal-local-runners` feature flag gating for the user assets connector

## 2026-11-02 - 1.6.3

### Fixed

- Gate the user assets connector behind the `reveal-local-runners` feature flag

## 2026-11-02 - 1.6.2

### Added

- Add feature flag for revealing beta connectors

## 2026-10-19 - 1.6.1

### Fixed

- Fall back on `sAMAccountName` for the user name when there is no given name or surname, and for the account name when there is no UPN, a blank value counting as none, so built-in accounts such as `Guest` and `krbtgt` are no longer merged into a single `Unknown` asset

## 2026-10-16 - 1.6.0

### Added

- Add an internal action that runs one fetch cycle of the Microsoft AD user asset connector on an on-premise runner. It returns `has_more` when interrupted, so the platform runs it again.
- Declare the `cloud` and `on_premise` execution modes on the Microsoft AD user asset connector

### Changed

- Set a 120-second receive timeout on LDAP connections, so a hung Active Directory server cannot block an action or a connector forever

## 2026-07-13 - 1.5.8

### Fixed

- Reconnect LDAP connection on any `LDAPException` (including `LDAPSessionTerminatedByServerError`) during paged search, not only on socket errors

## 2026-07-09 - 1.5.7

### Fixed

- Fix duplication of assets by adding a cache in the context

## 2026-07-07 - 1.5.6

### Fixed

- Reconnect LDAP connection automatically when the socket is closed between asset fetch cycles

## 2026-07-06 - 1.5.5

### Fixed

- Classify machine/computer accounts (sAMAccountName or UPN local part ending with `$`) as `SYSTEM` instead of `USER`
- Discard AD UPN-style values (e.g. `compte$@domain.ad.recouv`) from `email_addr` — they are not real email addresses

## 2026-04-24 - 1.5.4

### Fixed

- Fix `AttributeError` on `basedn` field due to Pydantic v1/v2 mismatch in `MicrosoftADConnectorConfiguration`

## 2026-04-10 - 1.5.3

### Fixed

- Fix field mappings in `user_mapping.yml` to align with the actual OCSF models

## 2026-04-14 - 1.5.2

### Changed

- Upgrade sekoia-automation-sdk to 1.22.5
- Update asset connector to use typed `LDAPUserAttributes` model instead of raw `dict[str, Any]`

## 2026-03-04 - 1.5.1

### Changed

- Replace `display_name` filter parameter with `email` (mail attribute) for more precise user disambiguation across all user actions

### Fixed

- LDAP search filter incorrectly built when `username` is `None` or empty, causing the OR clause to match nothing (e.g. `(samaccountname=)`)
- When only `email` is provided without `username`, the filter now correctly resolves to `(mail=<email>)` instead of the broken `(&(|(samaccountname=)...)(mail=<email>))`
- Raise `ValueError` early when both `username` and `email` are missing

## 2026-03-04 - 1.5.0

### Added

- Support for `display_name` parameter to narrow LDAP search when multiple users share the same email
- Support for `apply_to_all` parameter to apply actions (disable, enable, reset password) to all matching users
## 2026-02-11 - 1.4.7

### Added

- Add asset connector mapping files for Microsoft Active Directory user assets

## 2025-02-09 - 1.4.6

### Changed

- Upgrade sekoia-automation-sdk to 1.22.2

## 2026-01-29 - 1.4.5

### Changed

- Update asset connector name

## 2026-01-23 - 1.4.4

### Changed

- Update internals field inside arguments of Microsoft AD asset connectors

## 2026-01-14 - 1.4.2

### Fixed

- Fixed handling of the userAccountControl attribute when returned as a list from LDAP queries
- Added some more logs for debugging


## 2025-11-20 - 1.4.1

### Fixed

- Update the capabilities of the user asset connector

## 2025-11-20 - 1.4.0

### Added

- Add for the first time user asset connector

## 2025-02-04 - 1.3.9

### Added

- Support Output file

## 2024-12-03 - 1.3.8

### Fixed

- Convert ldap search attributes to dict

## 2024-11-28 - 1.3.7

### Fixed

- Manage datetime from ldap search response

## 2024-11-27 - 1.3.6

### Fixed

- Manage empty attributes in AD search response

## 2024-11-27 - 1.3.5

### Fixed

- Manage non-serializable objects in search results

## 2024-10-30 - 1.3.4

### Fixed

- Change result type again

## 2024-10-30 - 1.3.3

### Fixed

- Change result type

## 2024-10-30 - 1.3.2

### Fixed

- Modify the module result

## 2024-10-28 - 1.3.1

### Added

- Add a module to search in AD

## 2024-05-28 - 1.3.0

### Changed

- Upgrade sekoia-automation-sdk

## 2023-12-15 - 1.2.1

### Changed

- Add some exceptions

## 2023-12-14 - 1.2.0

### Changed

- Improve the way to disable and enable account by getting the real userAccountControl.
- Add an Exception if there's no permission to do some actions

## 2023-11-29 - 1.1.0

### Changed

- Update LDAP query
- Add some tests

## 2023-11-23 - 1.0.0

### Added

- Add for the first time microsotf AD actions
