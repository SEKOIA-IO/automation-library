# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-16 - 1.39.4

### Changed

- Update `sekoia-automation-sdk` to 1.32.0, so that the connectors keep forwarding events after an error restarts their event loop (they failed every push with `Event loop is closed`)

## 2026-12-12 - 1.39.3

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 2026-12-03 - 1.39.2

### Fixed

- Use the short private DNS name as device hostname, never the public DNS name or the instance ID
- Skip instances without a usable private DNS name

## 2026-11-27 - 1.39.1

### Fixed

- Fix `Read-only file system: '/tmp/tls'` crash by linking `/tmp/tls` to `/dev/shm`, keeping `/tmp` mountable


## 2026-11-12 - 1.39.0

### Changed

- Migrate the module from Poetry to uv, with a `mise.toml` for test/lint/format tasks and Ruff replacing black/isort/autoflake
- Upgrade to Python 3.14 and `sekoia-automation-sdk` 1.27

## 2026-11-12 - 1.38.12

### Added

- Implement `reset_checkpoint` and `get_mapping_fields` for asset connectors

### Changed

- Upgrade sekoia-automation-sdk dependency

## 2026-11-10 - 1.38.11

### Fixed

- Fix the way to define the maximum size of spooled files

## 2026-11-10 - 1.38.10

### Fixed

- Limit the size of the events buffered in memory by the S3 connectors: events are pushed as soon as the buffer reaches 9 MB (configurable with `AWS_BATCH_MAX_BYTES`), in addition to the 10,000-event limit (`AWS_BATCH_SIZE`)

## 2026-11-10 - 1.38.9

### Fixed

- Fix S3 objects failing to be read (`ClientResponse.read() takes 1 positional argument but 2 were given`) since 1.38.8

## 2026-11-05 - 1.38.8

### Fixed

- Fix memory leak caused by the SQS queue URL cache retaining AWS sessions
- Reuse S3 and SQS wrappers (and their AWS sessions) across batches instead of recreating them for every object
- Parse parquet objects (VPC flow logs, OCSF) by batches
  - Integer fields nested in structs or lists that contain nulls may be serialized as floats (e.g. `443.0`) only in the batches holding a null
- Stream text VPC flow logs line by line instead of decoding the whole object in memory
- Flush events while reading an object in the S3 list connector instead of buffering the whole object
- Serialize SQS messages as they are received instead of keeping all parsed records in memory
- Speed up the line splitting of S3 logs: no more repeated buffer copies and rescans

## 2026-11-03 - 1.38.7

### Changed

- Allow to enable or disable the internal traffic filter for VPC flowlogs events.

## 2026-11-02 - 1.38.6

### Fixed

- Increase the default SQS message timeout visibility to 10 minutes (instead of 1 minute).

## 2026-11-02 - 1.38.5

### Fixed

- Process VPC Flow Logs Parquet files in batches of 1,000 rows instead of materializing the entire decoded file and its Python records at once, reducing peak memory usage. The compressed S3 object is still read into memory.
- Preserve file-wide nullable-integer serialization across Parquet batches, including files without null-count statistics and explicit pandas nullable integer dtypes.

## 2026-11-02 - 1.38.4

### Changed

- Increase the default SQS message timeout visibility to 10 minutes (instead of 1 minute).

## 2026-10-01 - 1.38.3

### Changed

- Optimize several connector methods to reduce memory usage and improve performance when processing large S3 objects, especially for CloudTrail and VPC Flowlogs events. This includes streaming data processing and more efficient event extraction.
- Use ijson for parsing JSON events in S3 objects, which is more memory-efficient for large datasets.

## 2026-09-29 - 1.38.2

### Changed

- S3 connectors: log the size of each fetched S3 object and the number of records parsed from it
- Avoid an extra in-memory copy of S3 objects when detecting gzip compression

### Fixed

- SQS-based S3 connectors: push the events of each SQS receive before deleting the messages, instead of
  accumulating events over several receives until 10,000 were collected (delayed events and data loss on restart)
- SQS: keep the consumed messages in the queue when their processing fails (e.g. intake push error), so they are
  redelivered instead of being deleted and lost

## 2026-09-04 - 1.38.1

### Fixed

- Fix device asset connector: stop setting `device.vendor_name` to "Amazon Web Services" for EC2 instances; AWS is the cloud provider, not the hardware vendor of the underlying physical device (which is not exposed by the EC2 API)

## 2026-07-31 - 1.38.0

### Added

- Collect reconnaissance events in the AWS S3 CloudTrail records trigger that were previously filtered out by the
  `List`/`Describe` prefix filters: `ec2:DescribeInstances`, `iam:ListRoles`, `iam:ListUsers`, `iam:ListAccessKeys`,
  `secretsmanager:ListSecrets` and `ssm:DescribeParameters`

## 2026-07-28 - 1.37.1

### Fixed

- Detect Apache Parquet-type VPC flow logs in the AWS S3 text flow logs trigger, and exit gracefully with a warning message instead of attempting UTF-8 decoding

## 2026-06-19 - 1.37.0

### Added

- Fix asset connector dependencies

## 2026-06-19 - 1.36.0

### Added

- Added S3 connector (without SQS)

### Changed

- Upgraded dependencies

## 2026-04-28 - 1.35.3

### Changed

- Remove useless file

## 2026-04-20 - 1.35.2

### Changed

- update aws asset connector (#2478)

## 2026-03-29 - 1.35.1

### Changed

- Update the yaml file for asset connector

## 2026-03-26 - 1.35.0

### Added

- Add STS support with temporary credentials caching

## 2026-03-25 - 1.34.1

### Fixed

- Add `prefix_filter` to connector configuration

## 2026-03-17 - 1.34.0

### Added

- Add optional `prefix_filter` parameter to all SQS-based S3 connectors. When set, only S3 objects whose key starts with the given prefix are processed. This allows filtering events when a single S3 bucket contains multiple log types (e.g. CloudTrail + other logs).

## 2026-02-24 - 1.33.17

### Changed

- Accept human-readable separators (e.g. literal `\n` instead of new line in a field)

## 2026-02-20 - 1.33.16

### Changed

- Upgrade sekoia-automation-sdk to 1.22.3

## 2026-02-18 - 1.33.15

### Changed

- Change the way to provide the SQS client and the S3 client to the connector and trigger

## 2026-02-12 - 1.33.14

### Added

- Add the ability to define the SQS message visibility timeout through env variable

## 2026-02-11 - 1.33.13

### Added

- Add asset connector mapping files for AWS device assets

## 2025-02-09 - 1.33.12

### Changed

- Upgrade sekoia-automation-sdk to 1.22.2

## 2026-01-29 - 1.33.11

### Changed

- Update asset connector name

## 2026-01-23 - 1.33.10

### Changed

- Update internals field inside arguments of AWS asset connectors

## 2026-01-22 - 1.33.9

### Changed

- Added internals field to AWS asset connectors

## 2025-12-11 - 1.33.8

### Changed

- Update device asset connector tests with comprehensive coverage for helper methods
- Add tests for network interfaces, security groups, and tag extraction methods
- Improve error handling verification in tests

## 2025-12-09 - 1.33.7

### Fixed

- Fix parsing AWS CloudFront logs header with tabs

## 2025-10-31 - 1.33.6

### Fixed

- Fix validation stuck issue

## 2025-10-06 - 1.33.5

### Changed

- Update conf asset connector

## 2025-09-30 - 1.33.4

### Fixed

- Fix the asset configuration

## 2025-09-05 - 1.33.3

### Fixed

- Add device and user assets connectors

## 2025-09-05 - 1.33.2

### Fixed

- Fix the SQS messages trigger to handle differently AWS notifications from raw messages

## 2025-04-07 - 1.33.1

### Added

- Add a semaphore to control the number of S3 Objects processed at the same time

### Changed

- Change the criteria to stop the consumption of SQS messages

### Fixed

- Free S3 Objects after processing to prevent high-memory usage

## 2025-03-22 - 1.33.0

### Changed

- Refactor the way to read the content of S3 Objects and extract the events
  * Previously: S3 object content was read fully into memory before processing which could lead to performance bottlenecks and increased memory usage.
  * Now: The system leverages a streaming approach, allowing events to be extracted on-the-fly as data is read, thereby improving performance and reducing resource utilization.

## 2025-03-05 - 1.32.6

### Changed

- Refactor the way to define the number of max messages fetched from the SQS queue

## 2025-03-05 - 1.32.5

### Fixed

- Fix typing issue and reset the records list when pushing it

## 2025-03-04 - 1.32.4

### Fixed

- Memory leak issue when parse too many events

## 2025-02-20 - 1.32.3

### Changed

- Bump version of AWS SDK

## 2024-11-22 - 1.32.2

### Fixed

- Override the stop method due to an issue in the sdk (fix in progress)

## 2024-11-20 - 1.32.1

### Changed

- Add a new metric to count the number of discarded events by the AWS VPC Flowlogs connector

## 2024-10-30 - 1.32.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-10-24 - 1.31.7

### Fixed

- Fix the parameter `skip_first` for the AWS VPC Flowlogs trigger and connector to not collect the CSV header

## 2024-09-20 - 1.31.6

### Changed

- Change the way to monitor the age of messages

## 2024-09-11 - 1.31.5

### Fixed

- Change the connector dedicated to collect OCSF events

## 2024-08-01 - 1.31.4

### Added

- Add two new metrics to follow the messages age

## 2024-07-22 - 1.31.3

### Added

- Add connector for OCSF documents

## 2024-07-10 - 1.31.2

### Fixed

- Only pause the connector when messages were not collected

## 2024-07-08 - 1.31.1

### Changed

- Change the way to report the lag, when no events were collected
- Refactor the way to pause the connector

## 2024-05-28 - 1.31.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-05-21 - 1.30.14

### Fixed

- Fix typo for the collected events metric

## 2024-05-21 - 1.30.13

### Added

- Add a metric for collected events

## 2024-05-13 - 1.30.12

### Changed

- Remove delete_consumed_messages setting from trigger configuration

## 2024-04-24 - 1.30.11

### Changed

- Remove beta flag on AWS CLoudfront connector

## 2024-03-29 - 1.30.10

### Changed

- Use environment variable instead of configuration for batch size.

## 2024-03-29 - 1.30.9

### Changed

- Update `sekoia-automation-sdk` to the latest version (1.12.2) to fix
  support to intake batch URL.

## 2024-03-22 - 1.30.8

### Changed

- Update `sekoia-automation-sdk` to the latest version (1.12.1) to fix
  support for connectors (Batch URL) (not yet released).

## 2024-03-05 - 1.30.7

### Changed

- Filtering some ec2 events

## 2024-02-28 - 1.30.6

### Changed

- Set delete_consumed_messages option to true as default

## 2024-02-27 - 1.30.5

### Changed

- Upgrade sekoia-automation-sdk

## 2024-02-15 - 1.30.4

### Changed

- Removing ec2 events with the unsupported lists and allowing otherwise

## 2024-02-13 - 1.30.3

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2024-02-08 - 1.30.2

### Fixed

- Fix the way to compute the delay

## 2024-01-11 - 1.29.6

### Fixed

- Set MessageVisibilty to 1 minutes in the SQS wrapper

## 2024-01-05 - 1.29.5

### Changed

- Filter internal communications in Flowlogs parquet records

## 2023-12-22 - 1.29.4

### Added

- Combine messages into batch before sending it to the intake

## 2023-12-07 - 1.29.3

### Added

- Add beta flag to the Cloudfront connector

## 2023-12-07 - 1.29.0

### Added

- Add for the first time the Cloudfront connector

## 2023-12-01 - 1.28.1

### Fixed

- Only pause, temporary, the connector if no events were forwarded

## 2023-12-01 - 1.28.0

### Changed

- Upgrade sekoia-automation-sdk


## 2023-11-21 - 1.27.2

### Fixed

- Register the flowlogs trigger

## 2023-11-21 - 1.27.1

### Fixed

- Bugfix with SQS connector push events to intake

## 2023-11-21 - 1.27.0

### Fixed

- Fix connector startup problems

## 2023-10-18 - 1.26.0

### Changed

- Refactoring of main functionality to make it more robust and easier to maintain

## 2023-10-27 - 1.25.0

### Changed

- Exclude GetRecords and GetObject events from collection

## 2023-10-26 - 1.24.0

### Changed

- Add new Flowlogs connector to collect VPC Flowlogs

## 2023-10-17 - 1.22.5

### Changed

- Add filters to collect only valid events

## 2023-09-21 - 1.22.3

### Changed

- Change the way to start the workers in the deprecated S3 flow logs connector
