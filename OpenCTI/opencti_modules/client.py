import atexit
import json
import logging
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

from pycti import OpenCTIApiClient
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from opencti_modules.models import OpenCTIModuleConfiguration

# (connect, read) in seconds, passed as is to requests by pycti (pycti default: 300 s for both).
# A short connect timeout keeps an unreachable platform (dropped packets) from blocking the action
# for 4 x 60 s with the retries.
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 60
REQUESTS_TIMEOUT = (CONNECT_TIMEOUT, READ_TIMEOUT)
# pycti loggers. pycti sets their level with logging.basicConfig(), which is a no-op once the SDK has configured
# logging: without this, every listing is logged with its filters at INFO.
PYCTI_LOGGERS = ("api", "admin")
RETRY_TOTAL = 3
PEM_CERTIFICATE_HEADER = "-----BEGIN CERTIFICATE-----"
MANIFEST_PATH = Path(__file__).resolve().parents[1] / "manifest.json"

LogFunction = Callable[[str, str], None]


def module_version() -> str:
    try:
        return str(json.loads(MANIFEST_PATH.read_text())["version"])
    except OSError, ValueError, KeyError:
        return "1.0"


# pycti appends it to its User-Agent; must match ^[A-Za-z]+/\d+(\.[a-z]*\d+)*$
PROVIDER = f"SekoiaIO/{module_version()}"


def build_retry() -> Retry:
    """Retry policy for the OpenCTI GraphQL endpoint.

    Every GraphQL request is a POST. The actions of this module only send read queries, so POST is safe to retry.
    `raise_on_status=False` lets pycti turn the last response into its usual `ValueError(text)`.
    Read errors (timeouts) are not retried: the same query would time out again, 4 x 60 s.
    """
    return Retry(
        total=RETRY_TOTAL,
        read=0,
        backoff_factor=1,
        status_forcelist=[429, 502, 503, 504],
        allowed_methods=frozenset({"POST"}),
        respect_retry_after_header=True,
        raise_on_status=False,
    )


def write_ca_bundle(ca_certificate: str) -> str:
    """Write the PEM CA certificate to a private temporary file and return its path.

    requests only accepts a CA bundle as a file path. The file is removed when the process exits.
    """
    if PEM_CERTIFICATE_HEADER not in ca_certificate:
        raise ValueError(f"The CA certificate must be PEM-encoded and start with '{PEM_CERTIFICATE_HEADER}'")

    fd, path = tempfile.mkstemp(prefix="opencti-ca-", suffix=".pem")
    with os.fdopen(fd, "w") as bundle:
        bundle.write(ca_certificate.strip() + "\n")
    atexit.register(_remove_file, path)
    return path


def _remove_file(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def resolve_ssl_verify(configuration: OpenCTIModuleConfiguration, log: LogFunction | None = None) -> bool | str:
    """Value given to pycti `ssl_verify`, always explicit (pycti defaults to False).

    verify_certificate false -> False (warning); CA certificate set -> path of the PEM file; otherwise True.
    """
    if configuration.verify_certificate is False:
        if log is not None:
            log("TLS certificate verification of the OpenCTI platform is disabled", "warning")
        return False
    if configuration.ca_certificate:
        return write_ca_bundle(configuration.ca_certificate)
    return True


def build_client(configuration: OpenCTIModuleConfiguration, log: LogFunction | None = None) -> OpenCTIApiClient:
    """The only place an OpenCTIApiClient is built.

    The init health check is skipped: it swallows the real error and costs one extra request.
    """
    client = OpenCTIApiClient(
        url=configuration.base_url,
        token=configuration.api_token,
        ssl_verify=resolve_ssl_verify(configuration, log),
        log_level="error",  # pycti logs every listing with its filters at "info"
        json_logging=False,
        perform_health_check=False,
        requests_timeout=REQUESTS_TIMEOUT,
        provider=PROVIDER,
    )
    for name in PYCTI_LOGGERS:
        logging.getLogger(name).setLevel(logging.ERROR)

    adapter = HTTPAdapter(max_retries=build_retry())
    client.session.mount("https://", adapter)
    client.session.mount("http://", adapter)
    return client
