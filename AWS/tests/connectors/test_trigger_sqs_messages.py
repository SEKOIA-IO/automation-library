"""Contains tests for AwsSqsMessagesTrigger."""

import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import meteorjson
import pytest
from faker import Faker

from aws_helpers.sqs_wrapper import SqsWrapper
from connectors import AwsModule
from connectors.trigger_sqs_messages import AwsSqsMessagesTrigger, AwsSqsMessagesTriggerConfiguration


@pytest.fixture
def sqs_message() -> bytes:
    """
    Contains sqs message example.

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
        '"name":"aws-cloudtrail-111111111111-3abc4c4f","ownerIdentity":{"principalId":"A2ZXD4XGWPNOQ9"},'
        '"arn":"arn:aws:s3:::aws-cloudtrail-111111111111-3abc4c4f"},"object":{'
        '"key":"AWSLogs/aws-account-id=111111111111/aws-service=vpcflowlogs/aws-region=eu-west-3/year=2022/month'
        '=08/day=31/111111111111_vpcflowlogs_eu-west-3_fl-032a163fae170ae52_20220831T1255Z_2ad4bef5.log.parquet",'
        '"size":9234,"eTag":"0cdef8885755dff42b6fbd91732ae506","sequencer":"0062B9D834A809629F"}}}]}'
    )


@pytest.fixture
def connector_config(faker: Faker, intake_key: str) -> AwsSqsMessagesTriggerConfiguration:
    """
    Create a connector configuration.

    Args:
        faker: Faker
        intake_key: str

    Returns:
        AwsSqsMessagesTriggerConfiguration:
    """
    return AwsSqsMessagesTriggerConfiguration(
        intake_key=intake_key,
        frequency=faker.pyint(),
        queue_name=faker.word(),
    )


@pytest.fixture
def connector(
    aws_module: AwsModule,
    connector_config: AwsSqsMessagesTriggerConfiguration,
    symphony_storage: Path,
    mock_push_data_to_intakes: AsyncMock,
) -> AwsSqsMessagesTrigger:
    """
    Create a connector.

    Args:
        aws_module: AwsModule
        connector_config: AwsSqsMessagesTriggerConfiguration
        symphony_storage: Path
        mock_push_data_to_intakes: AsyncMock

    Returns:
        AwsSqsMessagesTrigger:
    """
    os.environ["AWS_BATCH_SIZE"] = "1"
    connector = AwsSqsMessagesTrigger(module=aws_module, data_path=symphony_storage)

    connector.configuration = connector_config

    connector.push_data_to_intakes = mock_push_data_to_intakes
    connector.log = MagicMock()
    connector.log_exception = MagicMock()

    return connector


@pytest.mark.asyncio
async def test_trigger_sqs_messages_client(
    aws_module: AwsModule, connector_config: AwsSqsMessagesTriggerConfiguration
):
    """
    Test trigger SQS messages sqs wrapper initialization.

    Args:
        aws_module: AwsModule
        connector_config: AwsSqsMessagesTriggerConfiguration
    """
    connector = AwsSqsMessagesTrigger()

    connector.module = aws_module
    connector.configuration = connector_config

    assert isinstance(connector.sqs_wrapper, SqsWrapper)


@pytest.mark.asyncio
async def test_trigger_sqs_messages(
    symphony_storage: Path, session_faker: Faker, sqs_message: str, connector: AwsSqsMessagesTrigger
):
    """
    Test trigger AwsSqsMessagesTriggerConfiguration.

    Args:
        symphony_storage: Path,
        session_faker: Faker
        sqs_message: str
        connector: AwsSqsMessagesTrigger
    """
    amount_of_messages = session_faker.pyint(min_value=5, max_value=100)

    valid_messages = [
        (sqs_message, session_faker.pyint(min_value=1, max_value=1000)) for _ in range(amount_of_messages)
    ]
    expected_messages = []
    expected_timestamps = []
    for data in valid_messages:
        message, timestamp = data

        expected_messages.extend(
            [meteorjson.dumps(record).decode("utf-8") for record in meteorjson.loads(message).get("Records", [])]
        )
        expected_timestamps.append(timestamp)

    expected_result = len(expected_messages), expected_timestamps

    mock_sqs_wrapper = MagicMock()
    mock_sqs_wrapper.receive_messages = MagicMock()
    mock_sqs_wrapper.receive_messages.return_value.__aenter__.return_value = valid_messages

    with patch.object(type(connector), "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs_wrapper):
        assert await connector.next_batch() == expected_result


@pytest.mark.asyncio
async def test_trigger_sqs_messages_with_one_failed(
    session_faker: Faker, sqs_message: str, connector: AwsSqsMessagesTrigger
):
    """
    Test trigger AwsSqsMessagesTriggerConfiguration with expected one failed message to decode.

    Args:
        session_faker: Faker
        sqs_message: str
        connector: AwsSqsMessagesTrigger
    """
    amount_of_messages = session_faker.pyint(min_value=1, max_value=100)
    failed_message_timestamp = session_faker.pyint(min_value=1, max_value=1000)
    valid_messages = [
        (sqs_message, session_faker.pyint(min_value=1, max_value=1000)) for _ in range(amount_of_messages)
    ]

    expected_messages = []
    expected_timestamps = []
    for data in valid_messages:
        message, timestamp = data

        expected_messages.extend(
            [meteorjson.dumps(record).decode("utf-8") for record in meteorjson.loads(message).get("Records", [])]
        )

        expected_timestamps.append(timestamp)

    expected_timestamps.append(failed_message_timestamp)

    expected_result = len(expected_messages), expected_timestamps

    mock_sqs_wrapper = MagicMock()
    mock_sqs_wrapper.receive_messages = MagicMock()
    mock_sqs_wrapper.receive_messages.return_value.__aenter__.return_value = valid_messages + [
        (session_faker.word(), failed_message_timestamp)
    ]

    with patch.object(type(connector), "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs_wrapper):
        assert await connector.next_batch() == expected_result


@pytest.mark.asyncio
async def test_trigger_sqs_with_custom_messages(
    symphony_storage: Path, session_faker: Faker, connector: AwsSqsMessagesTrigger
):
    """
    Test trigger AwsSqsMessagesTriggerConfiguration.

    Args:
        symphony_storage: Path,
        session_faker: Faker
        sqs_message: str
        connector: AwsSqsMessagesTrigger
    """
    amount_of_messages = session_faker.pyint(min_value=5, max_value=100)
    the_message = '{"message": "hello"}'

    valid_messages = [
        (the_message, session_faker.pyint(min_value=1, max_value=1000)) for _ in range(amount_of_messages)
    ]
    expected_messages = []
    expected_timestamps = []
    for data in valid_messages:
        message, timestamp = data

        expected_messages.extend([meteorjson.dumps(record).decode("utf-8") for record in meteorjson.loads(message)])
        expected_timestamps.append(timestamp)

    expected_result = len(expected_messages), expected_timestamps

    mock_sqs_wrapper = MagicMock()
    mock_sqs_wrapper.receive_messages = MagicMock()
    mock_sqs_wrapper.receive_messages.return_value.__aenter__.return_value = valid_messages

    with patch.object(type(connector), "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs_wrapper):
        assert await connector.next_batch() == expected_result


@pytest.mark.parametrize(
    "message, expected",
    [
        ({"Records": []}, True),
        ({"Records": [{}]}, True),
        ({}, False),
        ({"message": []}, False),
        ({"message": "hello"}, False),
        ({"Records": "string"}, False),
        ("string", False),
    ],
)
def test_is_aws_notification(message: dict, expected: bool, connector: AwsSqsMessagesTrigger):
    """
    Test is_aws_notification method.

    Args:
        message: dict
        expected: bool
        connector: AwsSqsMessagesTrigger
    """
    assert connector.is_aws_notification(message) is expected


@pytest.mark.asyncio
async def test_trigger_sqs_messages_pushes_serialized_events(
    connector: AwsSqsMessagesTrigger, mock_push_data_to_intakes: AsyncMock
):
    """Notifications and raw messages are pushed as serialized strings, one per record."""
    notification = {"Records": [{"id": 1}, {"id": 2, "nested": {"a": [1, 2]}}]}
    raw = {"event": "raw", "value": 3}
    messages = [(meteorjson.dumps(notification).decode("utf-8"), 1), (meteorjson.dumps(raw).decode("utf-8"), 2)]

    mock_sqs_wrapper = MagicMock()
    mock_sqs_wrapper.receive_messages = MagicMock()
    mock_sqs_wrapper.receive_messages.return_value.__aenter__.return_value = messages

    with patch.object(type(connector), "sqs_wrapper", new_callable=PropertyMock, return_value=mock_sqs_wrapper):
        assert await connector.next_batch() == (3, [1, 2])

    events = mock_push_data_to_intakes.call_args.kwargs["events"]
    assert events == [
        meteorjson.dumps(notification["Records"][0]).decode("utf-8"),
        meteorjson.dumps(notification["Records"][1]).decode("utf-8"),
        meteorjson.dumps(raw).decode("utf-8"),
    ]
    assert all(isinstance(event, str) for event in events)
