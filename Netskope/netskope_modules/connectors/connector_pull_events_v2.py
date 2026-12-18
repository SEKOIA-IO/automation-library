import time
from functools import cached_property
from json.decoder import JSONDecodeError
from threading import Event, Lock, Thread

import meteorjson
from netskope_api.iterator.const import Const
from netskope_api.iterator.netskope_iterator import NetskopeIterator
from pydantic import Field
from requests.exceptions import ConnectionError
from sekoia_automation.connector import Connector, DefaultConnectorConfiguration
from sekoia_automation.exceptions import ModuleConfigurationError
from sekoia_automation.storage import PersistentJSON

from netskope_modules import NetskopeModule
from netskope_modules.constants import MESSAGE_CANNOT_CONSUME_SERVICE
from netskope_modules.helpers import get_index_name, get_iterator_name, get_tenant_hostname
from netskope_modules.metrics import EVENTS_LAG, FORWARD_EVENTS_DURATION, OUTCOMING_EVENTS
from netskope_modules.types import NetskopeAlertType, NetskopeEventType

SECURITY_CHECK_DATAEXPORTS: list[tuple[NetskopeEventType, NetskopeAlertType | None]] = [
    (NetskopeEventType.ALERT, NetskopeAlertType.MALWARE),
    (NetskopeEventType.ALERT, NetskopeAlertType.MALSITE),
    (NetskopeEventType.ALERT, NetskopeAlertType.DLP),
]

# Client errors with which Netskope rejects the requested timestamp (out of the 72-hour retention window or in the
# future). Other client errors (authentication, missing endpoint, timeout, conflict, rate limiting) are not related to
# the timestamp: the seek is kept pending and retried
SEEK_REJECTED_STATUS_CODES = frozenset({400, 410, 416, 422})

EMPTY_BODY = "empty body"

# Fields of the Netskope Data Export payloads: a JSON object with none of them is not a Netskope response
NETSKOPE_PAYLOAD_FIELDS = frozenset({"ok", "result", "wait_time", "timestamp_hwm"})


def is_seek_rejected(status_code: int) -> bool:
    """
    Return True if the status code means that Netskope rejected the requested timestamp
    (out of the 72-hour retention window or in the future)
    """
    return status_code in SEEK_REJECTED_STATUS_CODES


class NetskopeEventConnectorConfiguration(DefaultConnectorConfiguration):
    api_token: str = Field(..., description="The API token")
    consumer_group: str | None = Field(
        None,
        description=(
            "A unique name to track event consumption. It must not be shared with another connector. A "
            "dedicated index is derived from it for each event type (default empty for auto-generated one). "
            "Netskope may limit the number of indexes per event type: to resume from the existing indexes "
            "when recreating the intake, set the same consumer group explicitly and leave the starting "
            "timestamp empty"
        ),
    )
    start_timestamp: int | None = Field(
        None,
        description=(
            "Epoch timestamp (in seconds) from which to start the collection. It must be within the last 72 "
            "hours, the Netskope retention window; if Netskope rejects it, the collection continues from the "
            "current position of the index. It is applied once; changing it restarts the collection from the "
            "new timestamp. Without it, Netskope starts a new consumer group from the oldest available events"
        ),
    )
    security_check_only: bool = Field(False, description="Collect only security-check alerts (malware, malsite, DLP)")


class NetskopeEventConsumer(Thread):
    def __init__(
        self,
        connector: NetskopeEventConnector,
        name: str,
        iterator: NetskopeIterator,
        index_name: str | None = None,
        start_timestamp: int | None = None,
    ):
        super().__init__()
        self.connector = connector
        self.name = name
        self.iterator = iterator
        self.index_name = index_name
        self.start_timestamp = start_timestamp
        self._stop_event = Event()

    def stop(self):
        self._stop_event.set()

    @property
    def running(self):
        return not self._stop_event.is_set()

    def _mark_start_timestamp_as_applied(self) -> None:
        """
        Remember that the starting timestamp was processed, so the next calls continue from the index position
        """
        if self.index_name is not None and self.start_timestamp is not None:
            self.connector.mark_index_as_initialized(self.index_name, self.start_timestamp)
        self.start_timestamp = None

    @staticmethod
    def _decode_content(response) -> tuple[dict | None, str | None]:
        """
        Return the JSON object of a response and, if the body of a successful response is not a valid
        Netskope payload, None with the reason. The reason never includes the events.
        """
        if response.status_code != 200:
            return {}, None

        if not response.content.strip():
            return None, EMPTY_BODY

        try:
            content = response.json()
        except JSONDecodeError as error:
            return None, f"invalid JSON ({error.msg} at position {error.pos})"

        if not isinstance(content, dict):
            return None, f"unexpected JSON {type(content).__name__}"

        if NETSKOPE_PAYLOAD_FIELDS.isdisjoint(content):
            return None, "unexpected JSON object: not a Netskope payload"

        # Netskope flags its payloads with "ok": 1. An error object (e.g. "ok": 0) is not a success.
        # The response fields are not logged: they may contain events
        if "ok" in content and content["ok"] != 1:
            return None, "Netskope error payload: ok is not 1"

        result = content.get("result", [])
        if not isinstance(result, list) or not all(isinstance(event, dict) for event in result):
            return None, "unexpected result: a list of events is expected"

        return content, None

    def next_batch(self):
        # save the starting time
        batch_start_time = time.time()

        # Fetch next events.
        # On the first call of a new iterator, position it at the starting timestamp if one is defined
        try:
            if self.start_timestamp is not None:
                self.connector.log(
                    message=f"Start consuming {self.name} from timestamp {self.start_timestamp}",
                    level="info",
                )
                response = self.iterator.download(self.start_timestamp)
            else:
                response = self.iterator.next()

        except ConnectionError as error:
            if "connection aborted" in str(error).lower():
                return

            raise

        except ValueError as error:
            if "invalid api token" in str(error).lower():
                self.connector.log(
                    message=f"Invalid API token for the service {self.name}. The consumer will be stopped.",
                    level="warning",
                )
                self.stop()
                return

            raise

        if response.status_code == 204:
            self.connector.log(message=f"No events to forward for {self.name}", level="info")
        if response.status_code == 403:
            try:
                message = response.json().get("message")
                if message == MESSAGE_CANNOT_CONSUME_SERVICE:
                    self.connector.log(
                        message=f"Cannot consume the service {self.name}. The consumer will be stopped.",
                        level="warning",
                    )
                    self.stop()
                    return
                else:
                    self.connector.log(
                        message=f"Cannot consume the service {self.name}. Error={message}",
                        level="error",
                    )
            except JSONDecodeError:
                self.connector.log(
                    message=f"Cannot consume the service {self.name}. Error={response.text}",
                    level="error",
                )
        elif response.status_code == 409:
            self.connector.log(
                message=(
                    f"Concurrency conflict for {self.name} on the index {self.index_name}: "
                    "another consumer is using the same consumer group. "
                    "Each connector must use its own consumer group."
                ),
                level="warning",
            )
        elif self.start_timestamp is not None and is_seek_rejected(response.status_code):
            # Netskope rejects timestamps outside its retention window (72 hours) or in the future.
            # Retrying the same seek would block the collection: continue from the current position instead
            self.connector.log(
                message=(
                    f"Netskope rejected the starting timestamp {self.start_timestamp} for {self.name} "
                    f"({response.status_code} {response.text}). The timestamp must be within the last 72 hours. "
                    "The collection continues from the current position of the index."
                ),
                level="warning",
            )
            self._mark_start_timestamp_as_applied()
        elif response.status_code > 299:
            self.connector.log(
                message=f"Failed to fetch events for {self.name}: {response.status_code} {response.text}",
                level="error",
            )

        decoded_content, decoding_error = self._decode_content(response)
        if self.start_timestamp is not None and response.status_code in (200, 204):
            # The seek is acknowledged with events (legacy backend) or an empty body (streaming backend):
            # the iterator is positioned and the next calls must continue from it.
            # Any other body (e.g. a gateway error page or a Netskope error object) keeps the seek pending
            if response.status_code == 204 or decoded_content is not None or decoding_error == EMPTY_BODY:
                self._mark_start_timestamp_as_applied()
            else:
                self.connector.log(
                    message=f"Unexpected response to the timestamp seek for {self.name} ({decoding_error}). "
                    "The seek will be retried",
                    level="warning",
                )
        elif decoding_error is not None:
            self.connector.log(message=f"Failed to decode the events of {self.name}: {decoding_error}", level="error")

        content = decoded_content or {}

        # Serialize events and extract the most recent timestamp
        batch_of_events = []
        most_recent_timestamp = 0
        for event in content.get("result", []):
            batch_of_events.append(meteorjson.dumps(event).decode("utf-8"))
            if event.get("timestamp", 0) > most_recent_timestamp:
                most_recent_timestamp = event["timestamp"]
        OUTCOMING_EVENTS.labels(intake_key=self.connector.configuration.intake_key, type=self.name).inc(
            len(batch_of_events)
        )

        if len(batch_of_events) > 0:
            self.connector.push_events_to_intakes(events=batch_of_events)

        # get the ending time and compute the duration to fetch the events
        batch_end_time = time.time()
        batch_duration = int(batch_end_time - batch_start_time)
        self.connector.log(
            message=f"Fetch and forward {len(batch_of_events)} events in {batch_duration} seconds",
            level="info",
        )
        FORWARD_EVENTS_DURATION.labels(intake_key=self.connector.configuration.intake_key, type=self.name).observe(
            batch_end_time
        )

        # compute the lag
        current_lag: int = 0
        if most_recent_timestamp > 0:
            now = time.time()
            current_lag = int(now - most_recent_timestamp)

        # report the lag, unless the events could not be decoded (the lag is unknown)
        if decoded_content is not None:
            EVENTS_LAG.labels(intake_key=self.connector.configuration.intake_key, type=self.name).set(current_lag)

        # get the sleeping time from the response. Otherwise, compute the remaining sleeping time.
        delta_sleep = content.get("wait_time", 30 - batch_duration)
        # If greater than 0, sleep
        if delta_sleep > 0:
            self.connector.log(
                message=f"Next batch in the future. Waiting {delta_sleep} seconds",
                level="info",
            )
            time.sleep(delta_sleep)

    def run(self) -> None:
        try:
            while self.running:
                self.next_batch()
        except Exception as error:
            self.connector.log_exception(error, message=f"Failed to forward events for {self.name}")


class NetskopeEventConnector(Connector):
    """
    This connector fetches events from Netskope API
    """

    module: NetskopeModule
    configuration: NetskopeEventConnectorConfiguration

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.context = PersistentJSON("context.json", self._data_path)
        self._context_lock = Lock()

    @cached_property
    def tenant_hostname(self):
        return get_tenant_hostname(self.module.configuration.base_url)

    @cached_property
    def _user_agent(self):
        return "sekoiaio-connector/{}-{}".format(
            self.module.manifest.get("slug"),
            self.module.manifest.get("version"),
        )

    @cached_property
    def dataexports(self) -> list[tuple[NetskopeEventType, NetskopeAlertType | None]]:
        if self.configuration.security_check_only:
            return SECURITY_CHECK_DATAEXPORTS

        return [
            (NetskopeEventType.PAGE, None),
            (NetskopeEventType.APPLICATION, None),
            (NetskopeEventType.INCIDENT, None),
            (NetskopeEventType.AUDIT, None),
            (NetskopeEventType.INFRASTRUCTURE, None),
            (NetskopeEventType.NETWORK, None),
            (NetskopeEventType.ALERT, NetskopeAlertType.DLP),
            (NetskopeEventType.ALERT, NetskopeAlertType.WATCHLIST),
            (NetskopeEventType.ALERT, NetskopeAlertType.CTEP),
            (NetskopeEventType.ALERT, NetskopeAlertType.COMPROMISEDCREDENTIAL),
            (NetskopeEventType.ALERT, NetskopeAlertType.MALSITE),
            (NetskopeEventType.ALERT, NetskopeAlertType.MALWARE),
            (NetskopeEventType.ALERT, NetskopeAlertType.POLICY),
            (NetskopeEventType.ALERT, NetskopeAlertType.REMEDIATION),
            (NetskopeEventType.ALERT, NetskopeAlertType.QUARANTINE),
            (NetskopeEventType.ALERT, NetskopeAlertType.SECURITYASSESSMENT),
            (NetskopeEventType.ALERT, NetskopeAlertType.UBA),
        ]

    @cached_property
    def configuration_uuid(self) -> str:
        if self.module.connector_configuration_uuid is not None:
            return self.module.connector_configuration_uuid

        if self.module.trigger_configuration_uuid is not None:
            return self.module.trigger_configuration_uuid

        raise ValueError("Neither connector nor trigger configuration UUID is defined")

    def get_index_name(self, event_type: NetskopeEventType, alert_type: NetskopeAlertType | None) -> str:
        """
        return a index name for the iterator

        :param NetskopeEventType event_type: the type of the event
        :param NetskopeAlertType or None alert_type: the type of alert
        """
        # if a consumer group is defined, derive a dedicated index from it for each data export.
        # Netskope tracks the position of the iterator per index, so the index must not be shared between
        # data exports consumed concurrently
        if self.configuration.consumer_group and len(self.configuration.consumer_group) > 0:
            return f"{self.configuration.consumer_group}-{get_iterator_name(event_type, alert_type)}"

        return get_index_name(self.configuration_uuid, event_type, alert_type)

    def create_iterator(self, event_type: NetskopeEventType, alert_type: NetskopeAlertType | None) -> NetskopeIterator:
        params: dict[str, str] = {
            Const.NSKP_TOKEN: self.configuration.api_token,
            Const.NSKP_TENANT_HOSTNAME: self.tenant_hostname,
            Const.NSKP_EVENT_TYPE: event_type.value,
            Const.NSKP_ITERATOR_NAME: self.get_index_name(event_type, alert_type),
            Const.NSKP_USER_AGENT: self._user_agent,
        }

        if event_type == NetskopeEventType.ALERT:
            if alert_type is None:
                raise ValueError("alert_type cannot be null when event_type set to 'alert'")

            params[Const.NSKP_ALERT_TYPE] = alert_type.value

        return NetskopeIterator(params)

    def create_iterators(
        self, dataexports: list[tuple[NetskopeEventType, NetskopeAlertType | None]]
    ) -> dict[str, NetskopeIterator]:
        """
        Create iterators from the list of dataexports

        :param list dataexports: The list of dataexport
        :rtype: dict[str, NetskopeIterator]
        :return: The list of iterators as dict
        """
        iterators: dict[str, NetskopeIterator] = {}

        # for each data export,
        for event_type, alert_type in dataexports:
            # compute the name
            name = get_iterator_name(event_type, alert_type)

            # generate and save the iterator
            iterators[name] = self.create_iterator(event_type, alert_type)

        return iterators

    def get_start_timestamp(self, index_name: str) -> int | None:
        """
        Return the timestamp from which the index must be consumed,
        or None if the index was already positioned at the configured timestamp

        :param str index_name: The name of the index
        """
        start_timestamp = self.configuration.start_timestamp
        if start_timestamp is None:
            return None

        with self._context_lock, self.context as cache:
            initialized_indexes = cache.get("initialized_indexes")
            # a changed starting timestamp repositions the index
            if isinstance(initialized_indexes, dict) and initialized_indexes.get(index_name) == start_timestamp:
                return None

        return start_timestamp

    def mark_index_as_initialized(self, index_name: str, start_timestamp: int) -> None:
        """
        Remember the starting timestamp at which the index was positioned

        :param str index_name: The name of the index
        :param int start_timestamp: The timestamp at which the index was positioned
        """
        with self._context_lock, self.context as cache:
            initialized_indexes = cache.get("initialized_indexes")
            if not isinstance(initialized_indexes, dict):
                initialized_indexes = {}
            cache["initialized_indexes"] = {**initialized_indexes, index_name: start_timestamp}

    def create_consumer(self, name: str, iterator: NetskopeIterator) -> NetskopeEventConsumer:
        index_name = iterator.client.configs.get("iterator_name")
        start_timestamp = self.get_start_timestamp(index_name) if index_name else None
        return NetskopeEventConsumer(self, name, iterator, index_name=index_name, start_timestamp=start_timestamp)

    def start_consumers(self, iterators: dict[str, NetskopeIterator]) -> dict[str, NetskopeEventConsumer]:
        """
        Start the consumers from the list of iterators

        :param dict iterators: The list of iterators
        :rtype: dict[str, NetskopeDataConsumer]
        :return: The list of consumers as dict
        """
        consumers: dict[str, NetskopeEventConsumer] = {}

        # for each iterator
        for name, iterator in iterators.items():
            self.log(message=f"Start {name} consumer", level="info")

            # create the consumer
            consumers[name] = self.create_consumer(name, iterator)
            consumers[name].start()

        return consumers

    def supervise_consumers(
        self,
        consumers: dict[str, NetskopeEventConsumer],
        iterators: dict[str, NetskopeIterator],
    ):
        """
        Check the consumers and restart the dead ones

        :param dict consumers: The list of consumers
        :param dict iterators: The list of iterators
        """

        # for each iterator
        for name, iterator in iterators.items():
            # get the consumer
            consumer = consumers.get(name)

            # if missing or not alive
            if consumer is None or (not consumer.is_alive() and consumer.running):
                self.log(message=f"Restart {name} consumer", level="info")

                # (re-)create the consumer
                consumers[name] = self.create_consumer(name, iterator)
                consumers[name].start()

    def stop_consumers(
        self,
        consumers: dict[str, NetskopeEventConsumer],
        iterators: dict[str, NetskopeIterator],
    ):
        """
        Stop the consumers from the list of iterators

        :param dict consumers: The list of consumers
        :param dict iterators: The list of iterators
        """
        # for each iterator
        for name in iterators:
            # get the consumer
            consumer = consumers.get(name)

            # if the consumer is running
            if consumer is not None and consumer.is_alive():
                self.log(message=f"Stop {name} consumer", level="info")
                consumers[name].stop()

    def run(self):
        # raise a configuration error if the base_url is not defined
        if self.module.configuration.base_url is None:
            raise ModuleConfigurationError("The base url is undefined. Please set the url of the netskope api")

        try:
            # create iterators from data exports
            iterators = self.create_iterators(self.dataexports)
            # start consumers
            consumers = self.start_consumers(iterators)

            # while the connector is running
            while self.running:
                # supervise consumers
                self.supervise_consumers(consumers, iterators)

                # Wait 5 seconds for the next supervision
                time.sleep(5)

            self.stop_consumers(consumers, iterators)
        except Exception as error:
            self.log_exception(
                error,
                message=f"Failed to forward events from {self.module.configuration.base_url}",
            )
