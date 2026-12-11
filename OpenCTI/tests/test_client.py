import logging
import os
import stat
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import requests

from opencti_modules import client as client_module
from opencti_modules.client import (
    PROVIDER,
    REQUESTS_TIMEOUT,
    _remove_file,
    build_client,
    build_retry,
    module_version,
    normalize_base_url,
    raise_for_non_200,
    resolve_ssl_verify,
    write_ca_bundle,
)
from opencti_modules.errors import OpenCTIHTTPError
from opencti_modules.models import OpenCTIModuleConfiguration

CA_PEM = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n"


def configuration(**kwargs) -> OpenCTIModuleConfiguration:
    return OpenCTIModuleConfiguration(base_url="https://opencti.example.com/", api_token="token", **kwargs)


def test_ssl_verify_default_true():
    assert resolve_ssl_verify(configuration()) is True


def test_ssl_verify_ca_path():
    path = resolve_ssl_verify(configuration(ca_certificate=CA_PEM))
    try:
        assert isinstance(path, str)
        assert Path(path).read_text() == CA_PEM.strip() + "\n"
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    finally:
        _remove_file(path)  # type: ignore[arg-type]
    _remove_file(path)  # type: ignore[arg-type]  # already removed: must not raise


def test_ca_bundle_is_written_once_per_certificate():
    other_pem = CA_PEM.replace("MIIB", "MIIC")
    first = write_ca_bundle(CA_PEM)
    try:
        assert write_ca_bundle(CA_PEM) == first
        assert write_ca_bundle("\n" + CA_PEM + "\n") == first  # same certificate once stripped
        other = write_ca_bundle(other_pem)
        assert other != first
        assert Path(other).read_text() == other_pem.strip() + "\n"
    finally:
        _remove_file(first)
        _remove_file(other)


def test_ca_bundle_is_rewritten_when_removed():
    first = write_ca_bundle(CA_PEM)
    _remove_file(first)
    second = write_ca_bundle(CA_PEM)
    try:
        assert Path(second).read_text() == CA_PEM.strip() + "\n"
    finally:
        _remove_file(second)


def test_ssl_verify_disabled_ignores_ca_and_warns():
    log = Mock()
    assert resolve_ssl_verify(configuration(verify_certificate=False, ca_certificate=CA_PEM), log) is False
    log.assert_called_once_with("TLS certificate verification of the OpenCTI platform is disabled", "warning")


def test_write_ca_bundle_rejects_non_pem():
    with pytest.raises(ValueError, match="PEM-encoded"):
        write_ca_bundle("not a certificate")


def test_build_client_parameters():
    with patch.object(client_module, "OpenCTIApiClient", wraps=client_module.OpenCTIApiClient) as constructor:
        client = build_client(configuration())

    constructor.assert_called_once_with(
        url="https://opencti.example.com",  # trailing "/" removed
        token="token",
        ssl_verify=True,
        log_level="error",
        json_logging=False,
        perform_health_check=False,
        requests_timeout=REQUESTS_TIMEOUT,
        provider=PROVIDER,
    )
    assert client.api_url == "https://opencti.example.com/graphql"
    assert client.session_requests_timeout == (10, 60)
    assert PROVIDER == f"SekoiaIO/{module_version()}"


def test_build_client_silences_pycti_info_logs():
    logging.getLogger("api").setLevel(logging.NOTSET)
    build_client(configuration())
    assert logging.getLogger("api").getEffectiveLevel() == logging.ERROR
    assert logging.getLogger("admin").getEffectiveLevel() == logging.ERROR


@pytest.mark.parametrize("scheme", ["https://", "http://"])
def test_build_client_mounts_retry_adapter(scheme):
    client = build_client(configuration())
    retry = client.session.get_adapter(f"{scheme}opencti.example.com").max_retries
    assert retry.total == 3
    assert retry.backoff_factor == 1
    assert set(retry.status_forcelist) == {429, 502, 503, 504}
    assert retry.allowed_methods == frozenset({"POST"})
    assert retry.raise_on_status is False
    assert retry.read == 0  # a timed out query is not replayed
    assert retry.other == 0  # nor a TLS error
    assert retry.respect_retry_after_header is True
    assert retry.retry_after_max == 10


def test_module_version_fallback(tmp_path):
    with patch.object(client_module, "MANIFEST_PATH", tmp_path / "missing.json"):
        assert module_version() == "1.0"


@pytest.mark.parametrize(
    "base_url",
    [
        "http://opencti.example.com",
        "HTTP://opencti.example.com",
        "ftp://opencti.example.com",
        "opencti.example.com",
        "https://",
    ],
)
def test_build_client_refuses_non_https_url(base_url):
    with (
        patch.object(client_module, "OpenCTIApiClient") as api_client,
        patch.object(client_module, "write_ca_bundle") as write_bundle,
    ):
        with pytest.raises(ValueError, match="must be an HTTPS URL"):
            build_client(OpenCTIModuleConfiguration(base_url=base_url, api_token="token", ca_certificate=CA_PEM))
    api_client.assert_not_called()
    write_bundle.assert_not_called()


def test_build_client_accepts_uppercase_https_scheme():
    client = build_client(OpenCTIModuleConfiguration(base_url="HTTPS://opencti.example.com", api_token="token"))
    assert client.api_url.lower() == "https://opencti.example.com/graphql"


def test_long_retry_after_is_capped():
    retry = build_retry()
    assert retry.parse_retry_after("3600") == 10
    assert retry.parse_retry_after("2") == 2


@pytest.mark.parametrize(
    ("base_url", "expected"),
    [
        ("https://opencti.example.com", "https://opencti.example.com"),
        ("  https://opencti.example.com/  ", "https://opencti.example.com"),
        ("https://opencti.example.com/graphql", "https://opencti.example.com"),
        ("https://opencti.example.com/GraphQL/", "https://opencti.example.com"),
        ("https://example.com/opencti/graphql", "https://example.com/opencti"),
        ("https://example.com/graphql-proxy", "https://example.com/graphql-proxy"),
        ("https://graphql", "https://graphql"),  # a host named graphql is kept
        ("https://graphql/", "https://graphql"),
        ("https://graphql:4000/graphql", "https://graphql:4000"),
    ],
)
def test_normalize_base_url(base_url, expected):
    assert normalize_base_url(base_url) == expected


def test_build_client_uses_the_normalized_url():
    client = build_client(OpenCTIModuleConfiguration(base_url=" https://opencti.example.com/graphql ", api_token="t"))
    assert client.api_url == "https://opencti.example.com/graphql"


@pytest.mark.parametrize(("status", "raises"), [(200, False), (302, False), (400, True), (503, True), (204, True)])
def test_non_200_hook(status, raises):
    response = requests.Response()
    response.status_code = status
    response._content = b"body"
    if status == 302:
        response.headers["Location"] = "https://opencti.example.com/other"
    if raises:
        with pytest.raises(OpenCTIHTTPError) as error:
            raise_for_non_200(response)
        assert (error.value.status_code, error.value.text) == (status, "body")
        assert isinstance(error.value, ValueError)  # same family as pycti's ValueError(text)
    else:
        raise_for_non_200(response)


def test_build_client_installs_the_hook_and_strips_the_token():
    client = build_client(OpenCTIModuleConfiguration(base_url="https://opencti.example.com", api_token=" token\r\n"))
    assert raise_for_non_200 in client.session.hooks["response"]
    assert client.api_token == "token"
