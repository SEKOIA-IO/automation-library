# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.2] - 2026-12-12

### Changed

- Update `sekoia-automation-sdk` to 1.30.0

## [1.0.1] - 2026-11-23

### Changed

- Replace the one-line module description with a full presentation of the integration
- Regenerate `uv.lock` to pick up the latest compatible dependency versions
- Raise test coverage to 100%
- Reorganise the tests to mirror the module layout

## [1.0.0] - 2026-11-03

### Added

- Initial release.
- Sync trigger that imports the Nextron Valhalla Sigma feed into the Sekoia Rules Catalog on a schedule: rules are created on first sight and updated in place afterwards. Updates replace the Valhalla content and keep the rule's `enabled` state and the settings made in Sekoia (entities, assets, parameters, event fields, similarity strategy, effort, validity, deprecation message, threats linked by the user). Rules whose update would change nothing are not sent again (`unchanged`). Transient Valhalla errors are retried, and a failed sync is retried after 15 and then 30 minutes (at most 2 early retries per 24 hours).
- Filters `min_sigma_level` (default `medium`) and `min_sigma_status` (default `experimental`); `enabled` for newly created rules.
- Sigma → ECS field conversion per `logsource.product`, verified against Sekoia's Windows parser. Rules with unmappable or colliding fields are skipped and counted instead of being pushed; a rule with unexpected field types is skipped as `<malformed>` without stopping the sync.
- Every rule carries the tags `nextron-valhalla`, `uuid-<valhalla_id>` and `status-<sigma status>`. A catalog scan at the start of each sync rebuilds the Valhalla → Sekoia mapping from these tags, so a new trigger configuration doesn't create duplicates. A known rule missing from the scan is looked up and only re-created if Sekoia answers 404. Feed rules without an `id` are counted under `skipped_no_id`.
- `preserve_rule_names` (text field, one entry per line or separated by `;`): rules matched by name or tag are not updated.
- Imported rules whose new version can't be converted keep their catalog version and are counted under `stale`.
- `disable_removed`: disables rules that left the feed or fell below the thresholds and tags them `valhalla-auto-disabled`. Skipped on an empty feed, a feed that shrank by more than 20% (until that persists for 3 syncs), or a stopped run. A rule missing from the scan (e.g. without the `nextron-valhalla` tag) is looked up before it is written off, and every rule is re-read right before it is disabled or re-enabled, so a change saved since the scan is kept. Any trigger configuration re-enables tagged rules once they are back in the feed and removes the tag; rules disabled by the user are never touched. `reenable_conflicts` reports rules that another trigger disabled again.
- Optional `community_uuid` module setting for keys that see several communities. Rules imported into several communities without it are reported as a module configuration error
- ATT&CK techniques linked as `related_object_refs` via the light intelligence objects endpoint; skipped after one warning if the key may not read it. A failed lookup keeps the existing links and is retried on the next sync.
- Startup check that the alert-type UUIDs used by the mapping exist. Invalid trigger arguments, a non-`https://` base URL and missing alert types are reported as configuration errors.
- `valhalla-sigma-catalog-sync` summary event with per-run counters.
