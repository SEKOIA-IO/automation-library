"""Contains tests for AbstractAwsS3QueuedConnector."""

import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import BinaryIO
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import meteorjson
import pytest
from faker import Faker

from aws_helpers.s3_wrapper import S3Wrapper
from aws_helpers.sqs_wrapper import SqsWrapper
from connectors import AwsModule
from connectors.s3 import AbstractAwsS3QueuedConnector, AwsS3QueuedConfiguration
from connectors.s3.provider import AwsAccountProvider
from tests.helpers import async_bytesIO


@pytest.fixture
def test_bucket(session_faker: Faker) -> str:
    """
    Create a test bucket.

    Args:
        session_faker: Faker

    Returns:
        str:
    """
    return session_faker.word()


@pytest.fixture
def test_key(session_faker: Faker) -> str:
    """
    Create a test key.

    Args:
        session_faker: Faker

    Returns:
        str:
    """
    return session_faker.word()


@pytest.fixture
def sqs_message(test_bucket: str, test_key: str) -> str:
    """
    Create a SQS message with necessary bucket and key.

    Args:
        test_bucket: str
        test_key: str

    Returns:
        str:
    """
    return (
        '{"Records":[{"eventVersion":"2.1","eventSource":"aws:s3","awsRegion":"eu-west-2",'
        '"eventTime":"2022-06-27T16:17:56.712Z","eventName":"ObjectCreated:Put","userIdentity":{'
        '"principalId":"AWS:AROAJ6N5EQDKQTHMBI5GS:regionalDeliverySession"},"requestParameters":{'
        '"sourceIPAddress":"52.56.67.70"},"responseElements":{"x-amz-request-id":"D4M2F8DTSQVJRX7C",'
        '"x-amz-id-2":"HFot7T6fvHiCaoyE2K/J/uRDPqoDlYOE8vBGZmc/I9Wc+U7RgOrA4qYLaxjbPEnCb1XW4MnrOQ8'
        '+AZoCeBJVR53QY1UEN4VT"},"s3":{"s3SchemaVersion":"1.0","configurationId":"FlowLogs","bucket":{'
        f'"name":"{test_bucket}"'
        ',"ownerIdentity":{"principalId":"A2ZXD4XGWPNOQ9"},'
        '"arn":"arn:aws:s3:::aws-cloudtrail-111111111111-3abc4c4f"},"object":{'
        f'"key":"{test_key}",'
        '"size":9234,"eTag":"0cdef8885755dff42b6fbd91732ae506","sequencer":"0062B9D834A809629F"}}}]}'
    )


@pytest.fixture
def abstract_queued_connector(
    aws_module: AwsModule,
    symphony_storage: Path,
    aws_s3_queued_config: AwsS3QueuedConfiguration,
    mock_push_data_to_intakes: AsyncMock,
) -> AbstractAwsS3QueuedConnector:
    """
    Create a connector.

    Args:
        aws_module: AwsModule
        symphony_storage: Path
        aws_s3_queued_config: AwsS3QueuedConfiguration
        mock_push_data_to_intakes: AsyncMock

    Returns:
        AbstractAwsS3QueuedConnector:
    """
    os.environ["AWS_BATCH_SIZE"] = "1"
    klass = type("TestAbstractAwsS3QueuedConnector", (AbstractAwsS3QueuedConnector, AwsAccountProvider), {})
    connector = klass(module=aws_module, data_path=symphony_storage)

    connector.configuration = aws_s3_queued_config

    connector.push_data_to_intakes = mock_push_data_to_intakes

    async def _parse_content(stream: BinaryIO) -> AsyncGenerator[str, None]:
        """
        Parse the content of a S3 object

        Args:
            stream: BinaryIO
        """
        content = await stream.read()

        result = content.decode("utf-8")
        if result:
            yield result

    connector._parse_content = MagicMock(side_effect=_parse_content)
    connector.log = MagicMock()
    connector.log_exception = MagicMock()

    return connector


def test_abstract_aws_s3_queued_connector_wrappers(abstract_queued_connector: AbstractAwsS3QueuedConnector):
    """
    Test AbstractAwsS3QueuedConnector s3 wrapper initialization.

    Args:
        abstract_queued_connector: AbstractAwsS3QueuedConnector
    """
    assert isinstance(abstract_queued_connector.s3_wrapper, S3Wrapper)
    assert isinstance(abstract_queued_connector.sqs_wrapper, SqsWrapper)


@pytest.mark.asyncio
async def test_abstract_aws_s3_queued_connector_next_batch(
    session_faker: Faker, abstract_queued_connector: AbstractAwsS3QueuedConnector, sqs_message: str
):
    """
    Test AbstractAwsS3QueuedConnector next_batch method.

    Args:
        session_faker: Faker
        abstract_queued_connector: AbstractAwsS3QueuedConnector
        sqs_message: str
    """
    amount_of_messages = session_faker.pyint(min_value=5, max_value=100)

    sqs_messages = [(sqs_message, session_faker.pyint(min_value=5, max_value=100)) for _ in range(amount_of_messages)]

    expected_timestamps = []
    for data in sqs_messages:
        _, timestamp = data

        expected_timestamps.append(timestamp)

    data_content = session_faker.word()
    expected_result = [data_content for _ in range(amount_of_messages)]

    async def read_key():
        return await async_bytesIO(data_content.encode("utf-8"))

    mock_sqs = MagicMock()
    mock_sqs.receive_messages = MagicMock()
    mock_sqs.receive_messages.return_value.__aenter__.return_value = sqs_messages

    mock_s3 = MagicMock()
    mock_s3.read_key = MagicMock()
    mock_s3.read_key.return_value.__aenter__.side_effect = read_key

    connector_type = type(abstract_queued_connector)
    with (
        patch.object(connector_type, "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs),
        patch.object(connector_type, "s3_wrapper", new_callable=PropertyMock, return_value=mock_s3),
    ):
        result = await abstract_queued_connector.next_batch()

    assert result[0] == len(expected_result)
    assert len(result[1]) == len(expected_timestamps)
    assert result == (len(expected_result), expected_timestamps)


async def test_abstract_aws_s3_queued_connector_next_batch_with_errored_message(
    session_faker: Faker, abstract_queued_connector: AbstractAwsS3QueuedConnector, sqs_message: str
):
    """
    Test AbstractAwsS3QueuedConnector next_batch method.

    Args:
        session_faker: Faker
        abstract_queued_connector: AbstractAwsS3QueuedConnector
        sqs_message: str
    """
    amount_of_messages = session_faker.pyint(min_value=5, max_value=100)

    valid_messages = [
        (sqs_message, session_faker.pyint(min_value=1, max_value=1000)) for _ in range(amount_of_messages)
    ] + [(session_faker.word(), session_faker.pyint(min_value=1, max_value=1000))]

    expected_timestamps = []
    for data in valid_messages:
        message, timestamp = data

        expected_timestamps.append(timestamp)

    data_content = session_faker.word()
    expected_result = [data_content for _ in range(amount_of_messages)]

    mock_sqs = MagicMock()
    mock_sqs.receive_messages = MagicMock()
    mock_sqs.receive_messages.return_value.__aenter__.return_value = valid_messages

    async def read_key():
        return await async_bytesIO(data_content.encode("utf-8"))

    mock_s3 = MagicMock()
    mock_s3.read_key = MagicMock()
    mock_s3.read_key.return_value.__aenter__.side_effect = read_key

    connector_type = type(abstract_queued_connector)
    with (
        patch.object(connector_type, "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs),
        patch.object(connector_type, "s3_wrapper", new_callable=PropertyMock, return_value=mock_s3),
    ):
        result = await abstract_queued_connector.next_batch()

    assert result[0] == len(expected_result)
    assert len(result[1]) == len(expected_timestamps)
    assert result == (len(expected_result), expected_timestamps)


async def test_abstract_aws_s3_queued_connector_next_batch_with_errored_message_1(
    session_faker: Faker,
    abstract_queued_connector: AbstractAwsS3QueuedConnector,
):
    """
    Test AbstractAwsS3QueuedConnector next_batch method.

    Args:
        session_faker: Faker
        abstract_queued_connector: AbstractAwsS3QueuedConnector
    """
    sqs_message = meteorjson.dumps({"Records": [{}]}).decode("utf-8")
    message_timestamp = session_faker.pyint(min_value=1, max_value=1000)
    sqs_messages = [(sqs_message, message_timestamp)]

    mock_sqs = MagicMock()
    mock_sqs.receive_messages = MagicMock()
    mock_sqs.receive_messages.return_value.__aenter__.return_value = sqs_messages

    connector_type = type(abstract_queued_connector)
    with patch.object(connector_type, "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs):
        result = await abstract_queued_connector.next_batch()

    assert result == (0, [message_timestamp])


async def test_abstract_aws_s3_queued_connector_next_batch_with_errored_message_2(
    session_faker: Faker,
    abstract_queued_connector: AbstractAwsS3QueuedConnector,
):
    """
    Test AbstractAwsS3QueuedConnector next_batch method.

    Args:
        session_faker: Faker
        abstract_queued_connector: AbstractAwsS3QueuedConnector
    """
    sqs_message = meteorjson.dumps({"Records": [{"s3": {"bucket": {"name": session_faker.word()}}}]}).decode("utf-8")
    message_timestamp = session_faker.pyint(min_value=1, max_value=1000)
    sqs_messages = [(sqs_message, message_timestamp)]

    mock_sqs = MagicMock()
    mock_sqs.receive_messages = MagicMock()
    mock_sqs.receive_messages.return_value.__aenter__.return_value = sqs_messages

    connector_type = type(abstract_queued_connector)
    with patch.object(connector_type, "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs):
        result = await abstract_queued_connector.next_batch()

    assert result == (0, [message_timestamp])


async def test_abstract_aws_s3_queued_connector_next_batch_with_empty_data_in_s3(
    session_faker: Faker, abstract_queued_connector: AbstractAwsS3QueuedConnector, sqs_message: str
):
    """
    Test AbstractAwsS3QueuedConnector next_batch method.

    Args:
        session_faker: Faker
        abstract_queued_connector: AbstractAwsS3QueuedConnector
        sqs_message: str
    """
    amount_of_messages = session_faker.pyint(min_value=5, max_value=100)

    valid_messages = [
        (sqs_message, session_faker.pyint(min_value=1, max_value=1000)) for _ in range(amount_of_messages)
    ]

    mock_sqs = MagicMock()
    mock_sqs.receive_messages = MagicMock()
    mock_sqs.receive_messages.return_value.__aenter__.return_value = valid_messages

    mock_s3 = MagicMock()
    mock_s3.read_key = MagicMock()
    mock_s3.read_key.return_value.__aenter__.return_value = b""

    connector_type = type(abstract_queued_connector)
    with (
        patch.object(connector_type, "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs),
        patch.object(connector_type, "s3_wrapper", new_callable=PropertyMock, return_value=mock_s3),
    ):
        result = await abstract_queued_connector.next_batch()

    assert result == (0, [message[1] for message in valid_messages])


@pytest.mark.asyncio
async def test_abstract_aws_s3_queued_connector_next_batch_with_prefix_filter(
    session_faker: Faker,
    aws_module: AwsModule,
    symphony_storage: Path,
    mock_push_data_to_intakes: AsyncMock,
):
    """
    Test that prefix_filter skips S3 objects whose key does not match the prefix.
    """
    prefix = "AWSLogs/123456789/CloudTrail/"
    matching_key = f"{prefix}eu-west-3/2026/03/12/log.json.gz"
    non_matching_key = "AWSLogs/123456789/OtherLogs/some-file.log"

    config = AwsS3QueuedConfiguration(
        intake_key=session_faker.word(),
        queue_name=session_faker.word(),
        prefix_filter=prefix,
    )

    klass = type("TestConnector", (AbstractAwsS3QueuedConnector, AwsAccountProvider), {})
    connector = klass(module=aws_module, data_path=symphony_storage)
    connector.configuration = config
    connector.push_data_to_intakes = mock_push_data_to_intakes
    connector.limit_of_events_to_push = 1  # ensure the loop terminates after 1 event

    data_content = session_faker.word()

    async def _parse_content(stream: BinaryIO) -> AsyncGenerator[str, None]:
        content = await stream.read()
        result = content.decode("utf-8")
        if result:
            yield result

    connector._parse_content = MagicMock(side_effect=_parse_content)
    connector.log = MagicMock()
    connector.log_exception = MagicMock()

    test_bucket = session_faker.word()
    matching_message = meteorjson.dumps(
        {
            "Records": [
                {
                    "s3": {
                        "bucket": {"name": test_bucket},
                        "object": {"key": matching_key},
                    }
                }
            ]
        }
    ).decode("utf-8")
    non_matching_message = meteorjson.dumps(
        {
            "Records": [
                {
                    "s3": {
                        "bucket": {"name": test_bucket},
                        "object": {"key": non_matching_key},
                    }
                }
            ]
        }
    ).decode("utf-8")

    timestamp = session_faker.pyint(min_value=1, max_value=1000)
    sqs_messages = [
        (matching_message, timestamp),
        (non_matching_message, timestamp),
    ]

    mock_sqs = MagicMock()
    mock_sqs.receive_messages = MagicMock()
    mock_sqs.receive_messages.return_value.__aenter__.return_value = sqs_messages

    async def read_key():
        return await async_bytesIO(data_content.encode("utf-8"))

    mock_s3 = MagicMock()
    mock_s3.read_key = MagicMock()
    mock_s3.read_key.return_value.__aenter__.side_effect = read_key

    connector_type = type(connector)
    with (
        patch.object(connector_type, "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs),
        patch.object(connector_type, "s3_wrapper", new_callable=PropertyMock, return_value=mock_s3),
    ):
        result = await connector.next_batch()

    # Only 1 message should be processed (the matching one)
    assert result[0] == 1
    # s3_wrapper.read_key should have been called only once (for the matching key)
    assert mock_s3.read_key.call_count == 1


@pytest.mark.asyncio
async def test_abstract_aws_s3_queued_connector_next_batch_without_prefix_filter(
    session_faker: Faker, abstract_queued_connector: AbstractAwsS3QueuedConnector
):
    """
    Test that when prefix_filter is None (default), all S3 objects are processed.
    """
    test_bucket = session_faker.word()
    key1 = "AWSLogs/CloudTrail/log1.json.gz"
    key2 = "OtherLogs/something.log"

    message1 = meteorjson.dumps(
        {"Records": [{"s3": {"bucket": {"name": test_bucket}, "object": {"key": key1}}}]}
    ).decode("utf-8")
    message2 = meteorjson.dumps(
        {"Records": [{"s3": {"bucket": {"name": test_bucket}, "object": {"key": key2}}}]}
    ).decode("utf-8")

    timestamp = session_faker.pyint(min_value=1, max_value=1000)
    sqs_messages = [(message1, timestamp), (message2, timestamp)]

    data_content = session_faker.word()

    async def read_key():
        return await async_bytesIO(data_content.encode("utf-8"))

    mock_sqs = MagicMock()
    mock_sqs.receive_messages = MagicMock()
    mock_sqs.receive_messages.return_value.__aenter__.return_value = sqs_messages

    mock_s3 = MagicMock()
    mock_s3.read_key = MagicMock()
    mock_s3.read_key.return_value.__aenter__.side_effect = read_key

    connector_type = type(abstract_queued_connector)
    with (
        patch.object(connector_type, "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs),
        patch.object(connector_type, "s3_wrapper", new_callable=PropertyMock, return_value=mock_s3),
    ):
        result = await abstract_queued_connector.next_batch()

    # Both messages should be processed
    assert result[0] == 2


@pytest.mark.asyncio
async def test_abstract_aws_s3_queued_connector_next_batch_pushes_before_deleting_messages(
    session_faker: Faker, abstract_queued_connector: AbstractAwsS3QueuedConnector, sqs_message: str
):
    """
    Test that the events of a receive are pushed before its messages are deleted, even when fewer
    events than the batch size are collected, and that the batch ends after a single receive.
    """
    abstract_queued_connector.limit_of_events_to_push = 10000
    sqs_messages = [(sqs_message, session_faker.pyint(min_value=1, max_value=1000)) for _ in range(10)]
    data_content = session_faker.word()
    calls: list[str] = []

    @asynccontextmanager
    async def receive_messages(**kwargs):
        calls.append("receive")
        yield sqs_messages
        calls.append("delete")

    async def push_data_to_intakes(events: list[str]) -> list[str]:
        calls.append("push")
        return events

    abstract_queued_connector.push_data_to_intakes = push_data_to_intakes

    async def read_key():
        return await async_bytesIO(data_content.encode("utf-8"))

    mock_sqs = MagicMock()
    mock_sqs.receive_messages = MagicMock(side_effect=receive_messages)

    mock_s3 = MagicMock()
    mock_s3.read_key = MagicMock()
    mock_s3.read_key.return_value.__aenter__.side_effect = read_key

    connector_type = type(abstract_queued_connector)
    with (
        patch.object(connector_type, "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs),
        patch.object(connector_type, "s3_wrapper", new_callable=PropertyMock, return_value=mock_s3),
    ):
        result = await abstract_queued_connector.next_batch()

    assert calls == ["receive", "push", "delete"]
    assert result == (len(sqs_messages), [timestamp for _, timestamp in sqs_messages])


@pytest.mark.asyncio
async def test_abstract_aws_s3_queued_connector_next_batch_does_not_delete_messages_on_push_failure(
    session_faker: Faker, abstract_queued_connector: AbstractAwsS3QueuedConnector, sqs_message: str
):
    """
    Test that the messages are not deleted when pushing the events to the intake fails.
    """
    abstract_queued_connector.limit_of_events_to_push = 10000
    sqs_messages = [(sqs_message, session_faker.pyint(min_value=1, max_value=1000))]
    data_content = session_faker.word()

    abstract_queued_connector.push_data_to_intakes = AsyncMock(side_effect=RuntimeError("intake unavailable"))

    async def read_key():
        return await async_bytesIO(data_content.encode("utf-8"))

    mock_s3 = MagicMock()
    mock_s3.read_key = MagicMock()
    mock_s3.read_key.return_value.__aenter__.side_effect = read_key

    mock_client = MagicMock()
    mock_client.receive_message = AsyncMock(
        return_value={
            "Messages": [
                {"Body": body, "ReceiptHandle": session_faker.word(), "Attributes": {"SentTimestamp": timestamp}}
                for body, timestamp in sqs_messages
            ]
        }
    )
    mock_client.delete_message = AsyncMock(return_value={})

    connector_type = type(abstract_queued_connector)
    with (
        patch.object(connector_type, "s3_wrapper", new_callable=PropertyMock, return_value=mock_s3),
        patch.object(SqsWrapper, "queue_url", AsyncMock(return_value=session_faker.url())),
        patch.object(SqsWrapper, "get_client") as mock_get_client,
    ):
        mock_get_client.return_value.__aenter__.return_value = mock_client

        with pytest.raises(RuntimeError):
            await abstract_queued_connector.next_batch()

    mock_client.delete_message.assert_not_called()


@pytest.mark.asyncio
async def test_abstract_aws_s3_queued_connector_next_batch_closes_the_parsed_events_on_push_failure(
    session_faker: Faker, abstract_queued_connector: AbstractAwsS3QueuedConnector, sqs_message: str
):
    """The parser is closed as soon as the object is left, not when the event loop finalizes it later."""
    closed = []

    async def parse_content(stream: BinaryIO) -> AsyncGenerator[str, None]:
        try:
            yield "event-1"
            yield "event-2"
        finally:
            closed.append(True)

    abstract_queued_connector._parse_content = MagicMock(side_effect=parse_content)
    # the push of the first event fails (the object is abandoned), the final push succeeds
    abstract_queued_connector.push_data_to_intakes = AsyncMock(side_effect=[RuntimeError("intake down"), []])

    async def read_key():
        return await async_bytesIO(b"data")

    mock_s3 = MagicMock()
    mock_s3.read_key = MagicMock()
    mock_s3.read_key.return_value.__aenter__.side_effect = read_key

    mock_client = MagicMock()
    mock_client.receive_message = AsyncMock(
        return_value={
            "Messages": [
                {"Body": sqs_message, "ReceiptHandle": session_faker.word(), "Attributes": {"SentTimestamp": 1}}
            ]
        }
    )
    mock_client.delete_message = AsyncMock(return_value={})

    with (
        patch.object(type(abstract_queued_connector), "s3_wrapper", new_callable=PropertyMock, return_value=mock_s3),
        patch.object(SqsWrapper, "queue_url", AsyncMock(return_value=session_faker.url())),
        patch.object(SqsWrapper, "get_client") as mock_get_client,
    ):
        mock_get_client.return_value.__aenter__.return_value = mock_client
        await abstract_queued_connector.next_batch()

    assert closed == [True]


@pytest.mark.asyncio
async def test_abstract_aws_s3_queued_connector_next_batch_flushes_on_max_bytes(
    session_faker: Faker,
    aws_module: AwsModule,
    symphony_storage: Path,
    mock_push_data_to_intakes: AsyncMock,
):
    """
    Test that the buffered events are pushed as soon as their size reaches the byte limit,
    even if the number of events is below the count limit.
    """
    config = AwsS3QueuedConfiguration(intake_key=session_faker.word(), queue_name=session_faker.word())

    klass = type("TestConnector", (AbstractAwsS3QueuedConnector, AwsAccountProvider), {})
    connector = klass(module=aws_module, data_path=symphony_storage)
    connector.configuration = config
    connector.push_data_to_intakes = mock_push_data_to_intakes
    connector.limit_of_events_to_push = 10000
    connector.max_batch_bytes = 25

    events = ["x" * 10] * 5

    async def _parse_content(stream: BinaryIO) -> AsyncGenerator[str, None]:
        for event in events:
            yield event

    connector._parse_content = MagicMock(side_effect=_parse_content)
    connector.log = MagicMock()
    connector.log_exception = MagicMock()

    message = meteorjson.dumps(
        {"Records": [{"s3": {"bucket": {"name": session_faker.word()}, "object": {"key": "file.log"}}}]}
    ).decode("utf-8")
    mock_sqs = MagicMock()
    mock_sqs.receive_messages = MagicMock()
    mock_sqs.receive_messages.return_value.__aenter__.return_value = [(message, 1)]

    async def read_key():
        return await async_bytesIO(b"")

    mock_s3 = MagicMock()
    mock_s3.read_key = MagicMock()
    mock_s3.read_key.return_value.__aenter__.side_effect = read_key

    connector_type = type(connector)
    with (
        patch.object(connector_type, "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs),
        patch.object(connector_type, "s3_wrapper", new_callable=PropertyMock, return_value=mock_s3),
    ):
        result = await connector.next_batch()

    assert result[0] == 5
    # 3 events (30 bytes) reach the 25-byte limit, then the 2 remaining events are pushed at the end
    assert [len(call.kwargs["events"]) for call in mock_push_data_to_intakes.call_args_list] == [3, 2]
