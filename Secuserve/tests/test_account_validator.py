from unittest.mock import MagicMock

import pytest
import requests
import requests_mock

from secuserve_modules.account_validator import SecuserveAccountValidator

from .conftest import API_URL


@pytest.fixture
def validator(module, data_storage):
    validator = SecuserveAccountValidator(module=module, data_path=data_storage)
    validator.log = MagicMock()
    validator.error = MagicMock()
    return validator


def test_validate_accepts_a_valid_api_key(validator):
    with requests_mock.Mocker() as mock:
        mock.get(API_URL, text="", headers={"X-Query-End-Time": "1727254500"})
        assert validator.validate() is True

        assert mock.last_request.headers["Authorization"] == "Bearer an-api-key"
        # a single second is asked for
        start, end = mock.last_request.qs["interval"][0].split("/")
        assert start == end

    validator.error.assert_not_called()


@pytest.mark.parametrize("status_code", [401, 500])
def test_validate_rejects_an_api_error(validator, status_code):
    with requests_mock.Mocker() as mock:
        mock.get(API_URL, status_code=status_code)
        assert validator.validate() is False

    validator.error.assert_called_once()


def test_validate_rejects_an_unreachable_api(validator):
    with requests_mock.Mocker() as mock:
        mock.get(API_URL, exc=requests.ConnectionError("connection refused"))
        assert validator.validate() is False

    validator.error.assert_called_once()
