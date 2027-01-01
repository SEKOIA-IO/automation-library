# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

## 2026-12-18 - 2.9.12

### Fixed

- Azure Network Watcher: read blobs incrementally: records are forwarded once instead of on every blob update, records written late are no longer dropped, and blobs are downloaded by chunks

## 2026-12-18 - 2.9.11

### Fixed

- Azure Blob connectors: the events lag is measured from the last blob that produced events and is 0 when there is nothing to collect (it was capped at one hour)
- Azure Blob connectors: a blob that can't be read no longer blocks the collection, and errors are retried after a pause

## 2026-12-18 - 2.9.10

### Fixed

- Azure Key Vault: read blobs incrementally: events are forwarded once instead of on every blob update, blobs are downloaded by chunks, and blobs holding a single event are no longer ignored

## 2026-12-18 - 2.9.9

### Fixed

- Azure Flow Logs: read blobs incrementally: records are forwarded once, records written late are no longer dropped, and blobs are downloaded by chunks

## 2026-12-18 - 2.9.8

### Fixed

- Azure Network Watcher: forward every flow tuple of a record, instead of only the last one
- Azure Network Watcher: each flow tuple carries the MAC address of the network interface of its flow, instead of the one of the record

## 2026-12-12 - 2.9.7

### Changed

- Replace `orjson` with `meteorjson` and update `sekoia-automation-sdk` to 1.30.0

## 2026-11-20 - 2.9.6

### Fixed

- Azure Blob Storage: read blobs incrementally by chunks, to fix memory exhaustion, duplicates and `412 ConditionNotMet` errors
- Azure Blob Storage: corrupted, overwritten or truncated blobs no longer block or stall the collection

### Changed

- Azure Blob Storage: lines longer than 16 MB are skipped, and blobs appended after 7 days of inactivity are read again from their start

## 2026-10-30 - 2.9.5

### Fixed

- Event Hub: log the records skipped by the categories filter once per batch instead of once per record, to stop blocking the event loop

## 2026-09-25 - 2.9.4

### Added

 - Add the ability to log the SHA1 checksum of each forwarded record for investigation purposes. Set `AZURE_LOG_RECORDS_CHECKSUM=on` to enable it.

## 2026-09-08 - 2.9.3

### Changed

- Upgrade Azure dependencies (azure-eventhub-checkpointstoreblob-aio, azure-storage-blob, azure-eventhub, azure-identity, uamqp, msgraph-sdk)

## 2025-12-10 - 2.9.2

### Fixed

- Fix resource not found exception
- Add checkpoint store initialization to prevent 404 errors when creating ownership blobs

## 2025-11-04 - 2.9.1

### Fixed

- Decrease the `AZURE_BATCH_SIZE` default value to 1000 in the Azure Blob Storage connectors

## 2025-10-10 - 2.9.0

### Fixed

- Cleanup Azure EntraId Connector

## 2025-09-16 - 2.8.0

### Added

- Azure EntraId Connector

## 2025-08-12 - 2.7.0

### Added

- Add filtering on the Azure EventHub connector to only process messages with a specific category if provided

## 2025-05-07 - 2.6.5

### Added

- Add new connector to collect Azure Network Watcher Virtual network flow logs

## 2024-12-04 - 2.6.4

### Fixed

- Add non json format

## 2024-11-20 - 2.6.3

### Fixed

- Remove shutdown to simplify the workflow
- Fix the way to handle stop


## 2024-11-15 - 2.6.2

### Fixed

- Make shutdown sync

## 2024-11-15 - 2.6.1

### Fixed

- Fix update epoch problem

## 2024-10-30 - 2.6.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-10-14 - 2.5.6

### Fixed

- Fix the way to handle graceful shutdown with async tasks

## 2024-09-30 - 2.5.5

### Changed

- Change the way we run async workflow

## 2024-09-20 - 2.5.4

### Changed

- Change the way to monitor the age of messages

## 2024-08-01 - 2.5.3

### Added

- Add two new metrics to follow the messages age

## 2024-07-24 - 2.5.2

### Fixed

- Reset event lag when no message was received

## 2024-07-04 - 2.5.1

### Added

- Compute the event lag from enqueued time for the messahe for the EventHub connector

## 2024-05-28 - 2.5.0

### Changed

- Upgrade sekoia-automation-sdk

## 2024-04-24 - 2.4.12

### Changed

- Remove beta flag from azure blob storage and azure network watcher connectors

## 2024-04-22 - 2.4.11

### Changed

- Update sekoia-automation-sdk

## 2024-04-09 - 2.4.10

### Fixed

- Fix the way to handle the Azure Key Vault Events

## 2024-04-09 - 2.4.9

### Added

- Add new connector to work with Azure Key Vault events

## 2024-04-09 - 2.4.8

### Changed

- Pause the blob storage connector when no records were forwarded

## 2024-04-09 - 2.4.7

### Changed

- Add more logs
- Refactor get_azure_blob_data with a new method that get the most recent blobs

## 2024-04-08 - 2.4.6

### Fixed

- Exclude empty lines from the records when processing through Azure Blob Storage

## 2024-03-21 - 2.4.5

### Added

- Add chunk size usage to Azure Blob Storage connector

## 2024-03-21 - 2.4.4

### Added

- Add new Azure Blob Storage connector. This connector is generic and do no actions on events

### Changed

- Rebrand the previous Azure Blob Storage connector into one specific for Azure Network Watcher.

## 2024-03-01 - 2.4.3

### Changed

- Add support for gzipped file in Azure Blob Storage

## 2024-02-13 - 2.4.2

### Changed

- Change event_lags metrics from Histogram to Gauge

## 2024-01-23 - 2.2.4

### Changed

- Use uamqp library instead of pyamqp for the EventHub connector

## 2023-12-12 - 2.2.3

### Fixed

- Fix the way to handle events in a message

## 2023-12-11 - 2.2.2

### Changed

- Change the way to extract records from the messages

## 2023-12-06 - 2.2.1

### Fixed

- Use a single loop

## 2023-11-30 - 2.2.0

### Changed

- Converted to async for better performance

### Removed

- Removed deprecated metrics code

## 2023-11-21 - 2.1.3

### Fixed

- Fix connector startup problems

## 2023-11-08 - 2.1.2

### Fixed

- Fix metrics

## 2023-10-24 - 2.1.1

### Fixed

- Added Beta Flag for Azure Blob Storage

## 2023-10-20 - 2.0.1

### Fixed

- Fix the import of connector

## 2023-10-02 - 2.0.0

### Added

- Add new connector to fetch events from Azure Blob storage.

### Changed

- Refactor the module
