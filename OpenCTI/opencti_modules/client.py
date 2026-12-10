import atexit
import json
import logging
import os
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import requests
from pycti import OpenCTIApiClient
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from opencti_modules.errors import OpenCTIHTTPError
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
# Upper bound of a server Retry-After (seconds, urllib3 default: 6 hours), so that a throttled action fails within
# about RETRY_TOTAL x RETRY_AFTER_MAX seconds instead of sleeping past its execution deadline
RETRY_AFTER_MAX = 10
PEM_CERTIFICATE_HEADER = "-----BEGIN CERTIFICATE-----"
MANIFEST_PATH = Path(__file__).resolve().parents[1] / "manifest.json"
# The API token is sent as a Bearer header on every request: never over cleartext HTTP
ALLOWED_SCHEMES = frozenset({"https"})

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
    Read errors (timeouts) are not retried: the same query would time out again, 4 x 60 s. A 504 from a proxy, which
    is often the same timeout, is still retried as the spec asks (with the backoff, not the 60 s timeout each time).
    Other errors (TLS, protocol) are not retried: a certificate problem does not fix itself, it is reported at once.
    Connection errors are still retried (connect budget: refused, unreachable, DNS, connect timeout).
    A Retry-After header is honored but capped to RETRY_AFTER_MAX seconds.
    """
    return Retry(
        total=RETRY_TOTAL,
        read=0,
        other=0,
        backoff_factor=1,
        status_forcelist=[429, 502, 503, 504],
        allowed_methods=frozenset({"POST"}),
        respect_retry_after_header=True,
        retry_after_max=RETRY_AFTER_MAX,
        raise_on_status=False,
    )


# One CA file per distinct certificate and per process: a long-lived module builds a client per action run
_ca_bundles: dict[str, str] = {}
_ca_bundles_lock = threading.Lock()


def write_ca_bundle(ca_certificate: str) -> str:
    """Return the path of a private temporary file holding the PEM CA certificate.

    requests only accepts a CA bundle as a file path. The file is written once per certificate and reused by the
    next clients (rewritten if it was removed); it is removed when the process exits.
    """
    if PEM_CERTIFICATE_HEADER not in ca_certificate:
        raise ValueError(f"The CA certificate must be PEM-encoded and start with '{PEM_CERTIFICATE_HEADER}'")

    content = ca_certificate.strip() + "\n"
    with _ca_bundles_lock:
        path = _ca_bundles.get(content)
        if path is not None and os.path.exists(path):
            return path

        fd, path = tempfile.mkstemp(prefix="opencti-ca-", suffix=".pem")
        with os.fdopen(fd, "w") as bundle:
            bundle.write(content)
        atexit.register(_remove_file, path)
        _ca_bundles[content] = path
        return path


def _remove_file(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def normalize_base_url(base_url: str) -> str:
    """The base URL given to pycti: trimmed, without a pasted `/graphql` suffix (pycti appends it) or trailing `/`.

    Raises ValueError for a URL that would send the API token in cleartext (or that is not a URL at all).
    """
    parts = urlsplit(base_url.strip())
    if parts.scheme.lower() not in ALLOWED_SCHEMES or not parts.netloc:
        raise ValueError(
            f"The base URL must be an HTTPS URL, e.g. https://opencti.example.com (got {base_url!r}). "
            "Plain HTTP is refused because it would expose the API token on the network"
        )
    # Only the path is trimmed: a host named "graphql" must stay as is
    path = parts.path.rstrip("/")
    if path.lower().endswith("/graphql"):
        path = path[: -len("/graphql")].rstrip("/")
    return urlunsplit(parts._replace(path=path)).rstrip("/")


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


def raise_for_non_200(response: requests.Response, *_args: Any, **_kwargs: Any) -> None:
    """Session response hook: a final non-200 answer raises OpenCTIHTTPError, which keeps the status code.

    It runs after the retries of the adapter (on the last answer only). Redirects are left to requests.
    pycti would raise ValueError(response.text) for the same answers, without the status.
    """
    if response.status_code != 200 and not response.is_redirect:
        raise OpenCTIHTTPError(response.status_code, response.text)


def build_client(configuration: OpenCTIModuleConfiguration, log: LogFunction | None = None) -> OpenCTIApiClient:
    """The only place an OpenCTIApiClient is built.

    The init health check is skipped: it swallows the real error and costs one extra request.
    Raises ValueError for a non-HTTPS base URL, before anything is written or sent.
    """
    url = normalize_base_url(configuration.base_url)
    client = OpenCTIApiClient(
        url=url,
        # A token pasted with a line break would make requests reject the header, echoing the token in the error
        token=configuration.api_token.strip(),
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
    client.session.hooks["response"].append(raise_for_non_200)
    return client
