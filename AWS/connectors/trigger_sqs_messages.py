"""Contains AwsSqsMessagesTrigger."""

import os
from typing import Any, Optional

import meteorjson

from connectors import AbstractAwsConnector, AbstractAwsConnectorConfiguration


class AwsSqsMessagesTriggerConfiguration(AbstractAwsConnectorConfiguration):
    """Contains configuration for AwsSqsMessagesTrigger."""

    sqs_frequency: int = 10
    chunk_size: int = 10000
    delete_consumed_messages: bool = True
    queue_name: str


class AwsSqsMessagesTrigger(AbstractAwsConnector):
    """Implementation of AWS SQS Messages trigger."""

    name = "AWS SQS Messages"
    configuration: AwsSqsMessagesTriggerConfiguration

    def __init__(self, *args: Any, **kwargs: Optional[Any]) -> None:
        """Init AbstractAwsS3QueuedConnector."""

        super().__init__(*args, **kwargs)
        self.limit_of_events_to_push = int(os.getenv("AWS_BATCH_SIZE", 10000))
        self.sqs_max_messages = int(os.getenv("AWS_SQS_MAX_MESSAGES", 10))
        self.sqs_visibility_timeout = int(os.getenv("AWS_SQS_VISIBILITY_TIMEOUT", 600))

    def is_aws_notification(self, message: Any) -> bool:
        """
        Check if message is AWS notification.

        Args:
            message: dict
        Returns:
            bool: True if message is AWS notification
        """
        return isinstance(message, dict) and "Records" in message and isinstance(message["Records"], list)

    async def next_batch(self) -> tuple[int, list[int]]:
        """
        Get next batch of messages.

        Contains main logic of the connector.

        Returns:
            tuple[list[str], list[int]]:
        """
        records: list[str] = []
        timestamps_to_log: list[int] = []

        continue_receiving = True
        while continue_receiving:
            async with self.sqs_wrapper.receive_messages(
                max_messages=self.sqs_max_messages,
                visibility_timeout=self.sqs_visibility_timeout,
            ) as messages:
                if not messages:
                    continue_receiving = False

                for data in messages:
                    message, message_timestamp = data

                    timestamps_to_log.append(message_timestamp)
                    try:
                        content = meteorjson.loads(message)
                        # records are serialized right away: keeping parsed dicts would multiply the memory used
                        if self.is_aws_notification(content):
                            # The message is an AWS notification, we extract the Records field
                            records.extend(
                                meteorjson.dumps(record).decode("utf-8") for record in content.get("Records", [])
                            )
                        else:
                            # The message is a raw message, we add it as is
                            records.append(meteorjson.dumps(content).decode("utf-8"))
                    except ValueError as e:
                        self.log_exception(
                            e,
                            message=f"Invalid JSON in message.\nInvalid message is: {message}",
                        )

            if len(records) >= self.limit_of_events_to_push or not records:
                continue_receiving = False

        self.log(message=f"Forwarding {len(records)} messages", level="info")

        result: list[str] = await self.push_data_to_intakes(events=records)

        return len(result), timestamps_to_log
