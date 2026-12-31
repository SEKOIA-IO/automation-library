# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-31 - 2.86.0

### Changed

- Alert and case triggers: identify each event by the UUID of its notification, so that an event sent twice starts its playbooks only once
- Update `sekoia-automation-sdk` to 1.33.0

## 2026-12-29 - 2.85.7

### Fixed

- Alert Created: save the name of the rule selected in `rule_filter` instead of the UUID of its definition, which never matches the rule UUID of the alerts

## 2026-12-23 - 2.85.6

### Changed

- Update Python dependencies (incl. `sekoia-automation-sdk` 1.32.1)

## 2026-12-16 - 2.85.5

### Fixed

- Wait up to 30 seconds for `Add events to a case`, which the API can take up to 20 seconds to answer, instead of retrying the request after 5 seconds and adding the events to the case again

## 2026-12-15 - 2.85.4

### Changed

- Update `sekoia-automation-sdk` to 1.30.1

## 2026-12-12 - 2.85.3

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 2026-12-09 - 2.85.2

### Fixed

- Search only the community of the alert when the `Alert Events Threshold` trigger fetches or counts its events, instead of every community of the API key

## 2026-11-30 - 2.85.1

### Changed

- Update Python dependencies (incl. `sekoia-automation-sdk` 1.29.0)

## 2026-11-24 - 2.85.0

### Added

- Case Updated: add the `changed_fields` output and the `changed_fields_filter` argument, to create a run only when one of the given fields changed
- Case Updated: add the `custom_fields_changes` output, with the custom fields added, updated or removed

### Fixed

- Case Updated: output the custom status of the case (`custom_status_uuid` and `custom_status_stage`), the priority under its declared name `priority_uuid`, and the verdict details sent with the update. A status change used to come out without any status

## 2026-11-23 - 2.84.0

### Added

- Create case: add `assignees` to assign avatars without building the subscribers, and `template_uuid` to apply a case template once the case is created
- Edit case: add `add_tags` and `remove_tags` to change the current tags without reading the case first, and `verdict_analysis` and `verdict_confidence`
- Create case and Edit case: accept the name of the custom status, the custom priority and the verdict, as well as their UUID, and list their names in the playbook editor
- Search Cases: filter on the title, short ID, priority, custom priority, custom status, verdict, custom field and update date
- Case Comment Created: output the author type of the comment (`created_by_type`), to skip the comments posted by playbooks, and the tags of the case

### Fixed

- Case Created: output the assignees of the case, read from its subscribers, instead of an empty list
- Create case and Edit case: default the subscription type to `assignee`, the only type the API accepts
- Search Cases: remove `has_more` from the results, the API does not return it

## 2026-11-13 - 2.83.0

### Changed

- Execute custom agent: list only the custom agents of the community in the agent selector

### Fixed

- Execute custom agent: explain the known errors of the generative API (agent not found, missing permission, agent already running, no Elevate subscription, quota exceeded) instead of failing with a raw HTTP error

## 2026-11-05 - 2.82.1

### Fixed

- Execute custom agent: run the agent by its UUID, to support agents without instructions

## 2026-11-03 - 2.82.0

### Added

- Execute custom agent: add the action, to run an agent from a playbook

## 2026-11-03 - 2.81.0

### Added

- Alert Created: support the `api` property on the `rule_filter` argument, to load its choices from the API
- Update Alert Status: support the `api` property on the `status` argument, to load its choices from the API

## 2026-11-02 - 2.80.0

### Added

- Search Cases: add the `match[type]` argument to also return automatically created cases

## 2026-10-26 - 2.79.1

### Changed

- Execute a query: relabel the `parameters` argument as "Parameters (SOL filters)" and describe how it maps to the SOL filters of the saved query

## 2026-10-02 - 2.79.0

### Added

- Edit Alert: add the `assignee` argument to assign the alert to a user

## 2026-09-30 - 2.78.1

### Fixed

- Do not crash the alert triggers when the Alert API returns a `null` verdict, which happens for verdicts set by Roy when the API key cannot read AI investigations

## 2026-09-18 - 2.78.0

### Added

- Add support for Fission execution engine.

### Changed

- Move from Poetry to `uv`.
- Move to Python 3.14.
- Replace deprecated `datetime.utcnow()` calls with `datetime.now(UTC)`.
- Get rid of unused dependencies (`ujson`, `black`, `kafka-python`).
- Update Python dependencies.

## 2026-09-15 - 2.77.1

### Fixed

- Raise an error in `Get Events` and `Get Event Field Common Values` actions when the event search job fails, instead of returning empty results
- Stop treating failed event search jobs as successful in `Alert Events Threshold` trigger

## 2026-09-14 - 2.77.0

### Added

- `Search Alerts` action: add the `match[resolved_title]` and `match[custom_field]` filters. `match[resolved_title]` matches the title displayed on the alert (the custom title, otherwise the rule name). `match[title]` only matches custom titles, so it returned no result for alerts titled after their rule.

## 2026-08-28 - 2.76.3

### Fixed

- Do not include community UUIDs in request for `Execute a Query` action to avoid permission issues

## 2026-08-27 - 2.76.2

### Fixed

- Apply gevent monkey-patching before any import pulls in `ssl` (via `requests`/`urllib3`), and restrict it to trigger executions. Patching an already-loaded `ssl` module caused `RecursionError` on HTTPS calls.

## 2026-08-27 - 2.76.1

### Fixed

- `Search Alerts`, `Search Cases` and `Get Alert` actions: only forward the query parameters the user actually set. The playbook node populates every argument declared in the manifest, including empty strings for untouched text filters and `False` for untouched booleans; the API treats any parameter present in the query string as an active filter (e.g. `match[title]=` matches nothing, `is_assigned_to_case=false` excludes assigned alerts), so these unset values made the searches return no result. They are now dropped, and kept booleans are normalized to lowercase `true` instead of Python's `True`.

## 2026-08-21 - 2.76.0

### Added

- Add a new `Case Comment Created` trigger for Operation Center cases, for enabling playbooks to react automatically when a comment is posted on a case (for example, forwarding analyst notes to third-party ticketing/case systems)

### Changed

- Improve case trigger test maintainability by refactoring repeated scenarios with `pytest.mark.parametrize`
- Significantly reduce case trigger test execution time while preserving behavior and assertions
- Refresh dependency lockfile (`poetry.lock`) with upgraded compatible package versions

### Fixed

- Increase reliability of case trigger behavior with additional tests covering edge cases (invalid sub-events, missing identifiers, API failures, and filter rejections)
- Reach 100% test coverage on `sekoiaio/triggers/cases.py`
- Improve case trigger resilience and troubleshooting with explicit API timeouts and richer error logs (request context included)

## 2026-08-13 - 2.75.3

### Added

- Add concise docstrings to all methods in `Add IOC to IOC Collection`
- Extend `Add IOC to IOC Collection` tests with edge cases (nested flattening, blank values, empty list, HTTP failure path) to reach 100% coverage on `sekoiaio/intelligence_center/add_ioc_to_ioc_collection.py`

### Changed

- Anonymize IOC/IP test samples with RFC 5737 and documentation IPv6 ranges to keep examples non-identifying while preserving input shapes
- Refactor `Add IOC to IOC Collection` tests to use `pytest.mark.parametrize` for repeated success and IP validation scenarios
- Use Pydantic v2 `TypeAdapter` to validate IPv4/IPv6 inputs in `add_IP_action` while preserving existing action behavior

### Fixed

- Fail explicitly in `Add IOC to IOC Collection` action when IP indicators are invalid (including CIDR notation like `/32`) instead of silently succeeding without creating indicators
- Add stricter IP validation to prevent green runs with empty `Results`/`Errors` when no valid IPv4/IPv6 indicator is actually submitted

### Removed

- Remove `indicators_path` from `Add IOC to IOC Collection` action JSON arguments because it was declared but not supported by the Python implementation

## 2026-06-15 - 2.75.2

### Added

- Add `Include revoked` parameter to `List Assets V2` action

## 2026-08-04 - 2.75.1

### Fixed

- Fix large/empty `description` field timeout errors in `Edit case` (`update_case`) playbook action:
  - Raise `timeout` default value from `5` to `60` seconds in `UpdateCase` class

## 2026-08-04 - 2.75.0

### Fixed

- Update Sekoia Automation SDK to 1.24.0

## 2026-07-31 - 2.74.5

### Fixed

- `Execute a Query` action now handles the case where a query run returns no results.

### Fixed

- Allow short ids when validating the arguments for the GetAlert action

## 2026-07-20 - 2.74.3

### Fixed

- `Update Alert Status` now supports alert custom statuses by UUID and by name.

## 2026-07-10 - 2.74.2

### Changed

- Upgraded `sekoia-automation-sdk` to `1.23.1` and migrated `GetAlert`, `CreateDataset`, `DeleteDataset`, `ExecuteAQuery`, and `ListQueries` action argument models from the `pydantic.v1` compatibility shim to native Pydantic v2, avoiding a v1/v2 model mixing error triggered by the newer SDK
- `GetAsset` action now validates its `uuid` argument as a native `UUID` via Pydantic instead of a hand-written blank-check validator, and no longer issues an HTTP request when called with an empty, malformed, or missing `asset_uuid`
- Migrate `AssetsMerge` and `SynchronizeAssetsWithAD` argument models from the `pydantic.v1` compatibility shim to native Pydantic v2, required to avoid a "Mixing V1 and V2 models" runtime error now that the SDK is bumped to `1.23.1`

### Fixed

- `GetAlert` action no longer issues an HTTP request when called with an empty or missing `uuid`; it validates the argument via a Pydantic model, now using a proper `uuid.UUID` type instead of a hand-written blank-check validator, and fails with a clear error instead

## 2026-07-07 - 2.74.1

### Fixed

- `GetAsset` action no longer issues an HTTP request when called with an empty `asset_uuid`; it now returns `None` with an error instead

## 2026-06-23 - 2.74.0

### Added

- Add Manual trigger for cases

## 2026-06-23 - 2.73.4

### Changed

- Update the logo

## 2026-06-15 - 2.73.3

### Added

- `Revoke an asset (V2)` action calling `PUT /v2/asset-management/assets/{uuid}/revoke`

### Changed

- `Delete an asset` and `Delete an asset (V2)` actions — the delete endpoints now return 403; use `Revoke an asset (V2)` instead

## 2026-06-10 - 2.73.2

### Changed

- Change Deprecate `List Assets` from description to name

## 2026-06-10 - 2.73.0

### Changed

- Deprecate `List Assets`

## 2026-06-01 - 2.72.4

### Fixed

- Improve AD asset synchronization action response handling for non-JSON API responses.
- Stop returning partial success payloads when AD asset synchronization encounters an error.

## 2026-06-04 - 2.72.3

### Fixed

- Fix the uuid for the SOL actions

## 2026-06-04 - 2.72.2

### Fixed

- Fix the `Create a Dataset` action to get the community uuid from the module, not the action

## 2026-06-04 - 2.72.1

### Fixed

- Fixed the `List Queries` action to include the correct `is_shared` parameter in the request parameters rather that the incorrect `is_shared_run` parameter.
- Fixed the `Create a Dataset` action to include the `community_uuid` parameter in the request data as it is required.
- The community UUID is taken from the action's `community_uuid` property.

## 2026-05-07 - 2.72.0

### Added

- Added the following `SOL`Actions.
  - `Execute a Query` : Execute an existing SOL query (by name or UUID) and return the results.
  - `List Queries` : List all existing SOL queries corresponding to the filter.
  - `Create a Dataset` : Create a new SOL dataset with a specified name and description.
  - `Delete a Dataset` : Delete an existing SOL dataset by name or UUID.

## 2026-05-07 - 2.71.6

### Changed

- Flatten nested IOC IP lists in the action `add_ioc_to_ioc_collection`.

## 2026-05-01 - 2.71.5

### Changed

- Refactor action to synchronize asset with Active Directory (AD)
- Log non-JSON responses while trying to synchronize asset with AD

## 2026-04-27 - 2.71.4

### Fixed

- Add checking ips for add iocs action.
- Add missing documentation of `Get Alert` action.

## 2026-03-27 - 2.71.3

### Fixed

- AlertEventsThresholdTrigger: Fix several bugs and robustness issues identified during code review
  - `cleanup_old_states()` was silently removing never-triggered alerts (used empty string instead of `created_at` as cutoff reference)
  - Time threshold trigger was using potentially stale `alert_info`; now re-reads from state after lock acquisition
  - `update_alert_info()` was not called when event count was absent from notification, preventing background thread from seeing the alert
  - Retry logic on API methods was broken by inner `try/except` swallowing errors before tenacity could retry
  - `_wait_for_search_job` had two redundant polling loops causing up to 300s blocking
  - Event count from notification was not validated as `int`
  - `custom_status` and `verdict` fields missing from trigger output on `alert:created` events

### Changed

- AlertEventsThresholdTrigger: Drop async search job fallback when notification has no event count — defaults to 0 and defers to background time threshold thread (removes blocking round-trip on hot path)
- AlertEventsThresholdTrigger: Purge per-alert locks on state cleanup to prevent unbounded memory growth
- AlertStateManager: Reduce S3 round-trips (2 per notification instead of 3–4); move cleanup off the notification hot path; remove duplicate error logging

## 2026-03-24 - 2.71.2

### Fixed

- Retrieve `custom_status` and `verdict` UUIDs directly from the alert object instead of from the relationship

## 2026-03-23 - 2.71.1

### Fixed

- Add `custom_status` option to `_retrieve_alert_from_alertapi` to retrieve custom status and verdict information for alert

## 2026-03-17 - 2.71.0

### Added

- Add custom status and verdict triggers and actions for alert

## 2026-02-25 - 2.70.0

### Added

- Add a test to check if we can update an asset with a list of tags
-
## 2026-02-27 - 2.69.2

### Fixed

- Add check for `indicators` field before main logic

## 2026-02-10 - 2.69.1

### Added

- Add optional `indicator` field in `AddIOCtoIOCCollectionAction`

## 2026-02-10 - 2.69.0

### Fixed

- Add check for `indicators` field in `AddIOCtoIOCCollectionAction`

## 2026-01-20 - 2.68.29

### Fixed

- AlertEventsThresholdTrigger: Fix time-based threshold triggering incorrectly on every notification. The time threshold now correctly waits for the configured `time_window_hours` to elapse before triggering:
  - Time threshold evaluation is now handled exclusively by the background thread, not on each Kafka notification
  - First occurrence no longer triggers immediately unless volume threshold is met
  - Properly tracks reference time (last trigger or first event) to determine when time window elapses

### Changed

- AlertStateManager: `get_alerts_pending_time_check()` now correctly checks if `time_window_hours` has elapsed since last trigger (or first event), instead of just checking if events are "recent"

### Added

- AlertEventsThresholdTrigger: Update tests to reflect new time threshold behavior (time-based triggering via background thread only)

## 2026-01-16 - 2.68.28

### Fixed

- AlertEventsThresholdTrigger: Fix race condition causing multiple triggers for same alert when receiving batch notifications. The issue was caused by:
  1. `get_alert_state()` reading stale data from in-memory cache instead of reloading from S3
  2. `update_alert_info()` being called before threshold evaluation, creating state entries with `last_triggered_event_count=0`

  Solution: Reload state from S3 before reading alert state, and move `update_alert_info()` call to only execute when threshold is NOT met (for the periodic time check thread).

### Added

- AlertEventsThresholdTrigger: Add 5 new tests for race condition fix covering:
  - `reload_state()` is called before `get_alert_state()`
  - `update_alert_info()` is called when threshold is NOT met
  - `update_alert_info()` is NOT called when threshold IS met
  - Concurrent notifications use latest state from S3
  - Batch notifications trigger correct number of times with correct event counts
- Fix flaky test `test_time_threshold_triggers` by stopping background thread during test execution

## 2026-01-07 - 2.68.27

### Fixed

- AlertEventsThresholdTrigger: Fix event counting by using `similar` field from Kafka notifications instead of non-existent `events_count` field from Alert API

### Added

- AlertEventsThresholdTrigger: Add support for `alert:created` notifications (previously only handled `alert:updated`)
- AlertEventsThresholdTrigger: Add alert info caching to reduce API calls (extract from notification on `alert:created`, cache on first API call for `alert:updated`)
- AlertEventsThresholdTrigger: Add periodic time threshold check thread for alerts that received events but didn't meet volume threshold
- AlertStateManager: Add new fields for caching (`alert_info`, `current_event_count`, `last_event_at`)
- AlertStateManager: Add new methods `update_alert_info()`, `get_alert_info()`, `get_alerts_pending_time_check()`, `get_all_alerts()`
- AlertStateManager: Bump state version from 1.0 to 1.1

## 2026-01-07 - 2.68.26

### Fixed

- AlertEventsThresholdTrigger: Fix FileNotFoundError when saving alert state to S3 by preserving the S3Path object and creating the parent directory before writing

## 2025-12-31 - 2.68.25

### Fixed

- AlertEventsThresholdTrigger: Fix FileNotFoundError when saving alert state to S3

## 2025-12-30 - 2.68.24

### Fixed

- AlertEventsThresholdTrigger: Use Path.open() instead of smart_open for SDK-managed paths to fix FileNotFoundError

### Added

- AlertEventsThresholdTrigger: Add 4 new tests for lock mechanisms and concurrency handling
- AlertStateManager: Add 15 comprehensive tests covering state persistence, cleanup, and error scenarios

## 2025-12-23 - 2.68.23

### Fixed

- AlertEventsThresholdTrigger: Migrate state storage from local filesystem to S3 to fix read-only filesystem errors in production
- AlertEventsThresholdTrigger: Add per-alert locks to prevent race conditions causing duplicate triggers
- AlertEventsThresholdTrigger: Implement bounded lock cache (max 1024) to prevent memory leaks
- AlertEventsThresholdTrigger: Fix inconsistent error handling in state loading
- AlertEventsThresholdTrigger: Add S3-specific exception handling (IOError, OSError) for better resilience

## 2025-12-23 - 2.68.22

### Fixed

- Fixed Pydantic v2 issue where unknown fields were rejected, preventing playbooks from activating successfully

## 2025-12-23 - 2.68.21

### Fixed

- Fixed missing import in main

## 2025-12-23 - 2.68.20

### Added

- Add three new configuration parameters: fetch_events, fetch_all_events, max_events_per_fetch
- Implement search jobs API integration for retrieving alert events
- Add dual-mode event fetching: all events vs new events since last trigger
- Save fetched events to events.json alongside alert.json
- Add comprehensive test coverage (18 new tests) for event fetching functionality
- Fix mypy type errors with proper None checks and type annotations
- Add graceful degradation: trigger continues if event fetching fails
- Update manifest with new configuration parameters and output schema

## 2025-12-18 - 2.68.19

### Changed

- Alert code refactoring

## 2025-12-17 - 2.68.18

### Added

- Added event based trigger on alert

## 2025-10-17 - 2.68.17

### Added

- Added action to list alerts

## 2025-11-18  - 2.68.16

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.21.1

## 2025-11-17 - 2.68.15

### Changed

- Deprecate old `Get Asset V2` action in favor of a new `Get Asset V2` action.

## 2025-11-04  - 2.68.14

### Fixed

- Add retries on Connection Timeouts when getting events from a search job

## 2025-10-28  - 2.68.13

### Changed

- Add more logs to the `Push events to Intake` action

### Fixed

- Change the way to initialize and release the PoolExecutor in the `Push events to Intake` action
- Compare event length as bytes length instead of string length

## 2025-09-25  - 2.68.12

### Added

- Added action to update an asset

## 2025-10-09 - 2.68.11

### Added

- Add some logs error
- Add tests to tests the logs

## 2025-10-08 - 2.68.10

### Fixed

- Fix `delete case action`

## 2025-10-06 - 2.68.9

### Changed

- Push chunks of events in parallel to Intake

### Fixed

- Only retry on certain status codes when pushing events to Intake

## 2025-10-06 - 2.68.8

### Changed

- Add events chunking to `Push events to Intake` action

## 2025-10-06 - 2.68.7

### Added

- Added action to list comments for a case

## 2025-10-03 - 2.68.6

### Fixed

- Add missing arguments to the `List Alerts` action.

## 2025-09-08 - 2.68.5

### Changed

- Increase the backoff factor when getting events
- Change the way to wait the completion of an event search job

## 2025-06-03 - 2.68.4

### Fixed

- Add retry logic when using GetAggregationQuery for ws connection.

## 2025-06-03 - 2.68.3

### Fixed

- Improve the description of the case identifier argument in the `Attach Alert to Case` action and `Add events to Case` action.
- Improve the description of the cases argument in the `Get Alert` action.

## 2025-05-28 - 2.68.2

### Fixed

- Returning empty list when fetching source references failed.

## 2025-05-28 - 2.68.1

### Fixed

- Returning confidence when resolving source references from Feed consumption.

## 2025-05-27 - 2.68.0

### Added

- Resolve source references in the objects by fetching them from the Sekoia.io API for Feed consumption.

## 2025-04-14 - 2.67.15

### Fixed

- Fix datetime serialization problem

## 2025-04-10 - 2.67.14

### Fixed

- Rename get asset in the main script

## 2025-04-10 - 2.67.13

### Fixed

- Rename the delete case action
- Rename the list of deleted alerts in the case alerts updated

### Added

- Add more tests about the filters used in the automation cases triggers

## 2025-04-07 - 2.67.12

### Fixed

- Fix on automation cases triggers

## 2025-04-03 - 2.67.11

### Added

- Addition of render filter in get_case

## 2025-04-02 - 2.67.10

### Fixed

- Support for file input - action synchronize asset - Fix output type

## 2025-03-20 - 2.67.9

### Added

- Addition of cases actions and triggers

## 2025-03-03 - 2.67.8

### Fixed

Support for file input - action synchronize asset - Fix output type

## 2025-03-18 - 2.67.7

### Fixed

Fix the return variable for the Get Common Values module

## 2025-02-04 - 2.67.6

### Added

Support for file input - action synchronize asset

## 2025-02-10 - 2.67.5

### Changed

- Update `Update Alert Status by name` to add a comment when changing alert status

## 2025-02-10 - 2.67.4

### Added

- Update Alert trigger with rule_names_filter

## 2025-01-27 - 2.67.3

### Fixed

- Fix `docker-parameters` of new action to update statuses by name

## 2025-01-21 - 2.67.2

### Changed

- Update the module description

## 2025-01-03 - 2.67.1

### Fixed

- Fix `list asset` action's arguments types
- Fix `create asset`'s url

## 2024-12-18 - 2.67.0

### Added

- Add an action to create a case
- Add an action to modify a case
- Add an action to get the details of a case
- Add an action to add a comment to a case

## 2024-12-09 - 2.66.2

### Changed

- Change `Update Alert Status` to support `status names` as input

## 2024-12-12 - 2.66.1

### Added

- Add an action to add events to a case

## 2024-12-10 - 2.65.12

### Changed

- Update synchronize asset action

## 2024-11-27 - 2.65.7

### Changed

- Update get alert action with an option to get the associated cases

## 2024-11-27 - 2.65.4

### Changed

- Add list, create and delete actions using asset management V2

## 2024-11-14 - 2.65.1

### Changed

- Add synchronize asset action

## 2024-11-12 - 2.65.0

### Changed

- Remove attribute `rule.description` when fetching alerts

## 2024-11-04 - 2.64.8

### Fixed

- Revert `Update Alert Status` changes from 2.64.7 to maintain compatibility

## 2024-10-18 - 2.64.7

### Changed

- Change `Update Alert Status` to support `status names` as input

## 2024-10-08 - 2.64.6

### Changed

- Changed the displayed name of the module

## 2024-10-08 - 2.64.5

### Added

- Add a module to merge assets

## 2024-10-08 - 2.64.4

### Changed

- Return more information in Sekoia Alert comment trigger

## 2024-10-04 - 2.64.3

### Changed

- Bump SDK

## 2024-10-03 - 2.64.2

### Fixed

- Fix required arguments in the `activate countermeasure` action

## 2024-08-30 - 2.64.1

### Changed

- Bump SDK to latest version

## 2024-08-12 - 2.64.0

### Changed

- Enforce default and limit specified in action manifests

## 2024-08-02 - 2.63.0

### Changed

- No need for a configuration for all Sekoia.io modules

## 2024-07-23 - 2.62.1

### Fixed

- Fixes potential errors in URLs

## 2024-07-23 - 2.62.0

### Changed

- Improve logging when fetching an alert failed.

## 2024-07-08 - 2.61.1

### Fixed

- Add miminum, maximum and default value for actions with limit parameter

## 2024-06-10 - 2.60.6

### Fixed

- Fixing typo on action_delete_rule.json

## 2024-06-10 - 2.60.5

### Changed

- Addition of default values on json files

## 2024-06-05 - 2.60.4

### Changed

- Fix docker_parameters for rule actions and add them to main.py

## 2024-06-04 - 2.60.3

### Changed

- Updated uuids of rules actions

## 2024-05-31 - 2.60.2

### Added

- Add Rules actions

## 2024-05-29 - 2.60.1

### Changed

- Ignore authenticated messages

## 2024-05-28 - 2.60.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-05-17 - 2.59.1

### Changed

- Add output results to Get context action
- Add some tests

## 2024-01-18 - 2.58.3

### Fixed

- Do not push empty bundles to the IC

## 2024-01-15 - 2.58.2

### Changed

- Improve 'Add IOC to IOC Collection' action

## 2024-01-04 - 2.58.1

### Changed

- Change description of rule filter to avoid confusion for users

## 2024-01-04 - 2.57.1

### Fixed

- Log an error when Alert API is not available after 10 retries.

## 2024-01-04 - 2.57.0

### Changed

- Read v2 notifications from Sekoia.io’s `liveapi`.

## 2024-01-04 - 2.56.3

### Changed

- Change log level from error to info when receiving a non v1 event

## 2023-12-12 - 2.56.1

### Changed

- Fix parameter names for add an IOC to an IOC Collection action

## 2023-12-12 - 2.56.0

### Added

- Action to add an IOC to an IOC Collection

## 2023-12-07 - 2.55.0

### Added

- Add heartbeat for triggers

## 2023-12-08 - 2.54.1

### Changed

- Fix retry policy when getting events

## 2023-12-01 - 2.54.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.2

## 2023-11-23 - 2.53.0

### Added

- Add support for custom CA certs bundle in triggers

## 2023-11-22 - 2.52.0

### Changed

- Upgrade dependencies: Sekoia-automation-SDK 1.8.1

## 2023-10-31 - 2.50.0

### Changed

- Update get context action

## 2023-10-10 - 2.47.0

### Added

- Add the action that let us get reports from a specific term
