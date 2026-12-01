import logging
import os
import stat
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from opencti_modules import client as client_module
from opencti_modules.client import (
    PROVIDER,
    REQUESTS_TIMEOUT,
    _remove_file,
    build_client,
    module_version,
    resolve_ssl_verify,
    write_ca_bundle,
)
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
        url="https://opencti.example.com/",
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
    assert PROVIDER == "SekoiaIO/1.0.0"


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


def test_module_version_fallback(tmp_path):
    with patch.object(client_module, "MANIFEST_PATH", tmp_path / "missing.json"):
        assert module_version() == "1.0"
