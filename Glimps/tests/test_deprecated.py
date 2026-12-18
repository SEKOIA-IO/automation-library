import os
import shutil
from unittest.mock import MagicMock, patch

import pytest
import requests_mock
from requests import Timeout
from tenacity import wait_none

from glimps.deprecated import DeprecatedRetrieveAnalysis, DeprecatedSubmitFileToBeAnalysed, MaxFileSizeExceedError


@pytest.mark.skipif("'GLIMPS_API_KEY' not in os.environ.keys()")
def test_integration_retrieve_analysis(symphony_storage):
    module_configuration = {
        "api_key": os.environ["GLIMPS_API_KEY"],
        "base_url": "https://gmalware.ggp.glimps.re",
    }
    prepare = DeprecatedSubmitFileToBeAnalysed(data_path=symphony_storage)
    prepare.module.configuration = module_configuration

    file_name = "eicar.txt"
    file_path = symphony_storage / file_name
    shutil.copyfileobj(open("tests/eicar.txt"), file_path.open("w+"))

    arguments = {"file": file_name}

    response = prepare.run(arguments)

    assert response is not None
    assert response.get("status", False) is True
    assert response.get("uuid")

    action = DeprecatedRetrieveAnalysis(data_path=symphony_storage)
    action.module.configuration = module_configuration

    arguments = {"uuid": response.get("uuid")}

    response = action.run(arguments)
    assert response is not None
    assert response.get("status", False) is True


def test_retrieve_analysis():
    action = DeprecatedRetrieveAnalysis()
    action.module.configuration = {
        "api_key": "api_key",
        "base_url": "https://gmalware.ggp.glimps.re",
    }

    arguments = {"uuid": "c5ff79ed-b2d2-4b1b-b93c-7197bdaa8445"}

    with requests_mock.Mocker() as mock:
        mock.get(
            "https://gmalware.ggp.glimps.re/api/lite/v2/results/c5ff79ed-b2d2-4b1b-b93c-7197bdaa8445",
            status_code=200,
            json={"uuid": "c5ff79ed-b2d2-4b1b-b93c-7197bdaa8445", "status": True},
        )
        response = action.run(arguments)

    assert response is not None
    assert response.get("status", False) is True
    assert response.get("uuid") == "c5ff79ed-b2d2-4b1b-b93c-7197bdaa8445"


@pytest.mark.skipif("'GLIMPS_API_KEY' not in os.environ.keys()")
def test_submit_file_to_be_analysed(symphony_storage):
    action = DeprecatedSubmitFileToBeAnalysed(data_path=symphony_storage)
    action.module.configuration = {
        "api_key": os.environ["GLIMPS_API_KEY"],
        "base_url": "https://gmalware.ggp.glimps.re",
    }

    file_name = "eicar.txt"
    file_path = symphony_storage / file_name
    shutil.copyfileobj(open("tests/eicar.txt"), file_path.open("w+"))

    arguments = {"file": file_name}

    response = action.run(arguments)

    assert response is not None
    assert response.get("status", False) is True


def test_submit_file_to_be_analysed_succeed(symphony_storage):
    action = DeprecatedSubmitFileToBeAnalysed(data_path=symphony_storage)
    action.module.configuration = {
        "api_key": "api_key",
        "base_url": "https://gmalware.ggp.glimps.re",
    }

    file_name = "eicar1.txt"
    file_path = symphony_storage / file_name
    with file_path.open("w+") as f:
        f.write("a" * 40000000)

    arguments = {"file": file_name}

    with requests_mock.Mocker() as mock:
        mock.post(
            "https://gmalware.ggp.glimps.re/api/lite/v2/submit",
            status_code=200,
            json={"uuid": "1da0cb84-c5cc-4832-8882-4a7e9df11ed2", "status": True},
        )
        response = action.run(arguments)

    assert response is not None
    assert response.get("status", False) is True
    assert response.get("uuid") == "1da0cb84-c5cc-4832-8882-4a7e9df11ed2"


def test_submit_file_to_be_analysed_filesize_exceed(symphony_storage):
    action = DeprecatedSubmitFileToBeAnalysed(data_path=symphony_storage)
    action.module.configuration = {
        "api_key": "api_key",
        "base_url": "https://gmalware.ggp.glimps.re",
    }

    file_name = "eicar2.txt"
    file_path = symphony_storage / file_name
    with file_path.open("w+") as f:
        f.write("b" * 40000001)

    arguments = {"file": file_name}

    with pytest.raises(MaxFileSizeExceedError):
        action.run(arguments)


def test_submit_file_to_be_analysed_logs_the_error_when_retries_are_exhausted(symphony_storage):
    action = DeprecatedSubmitFileToBeAnalysed(data_path=symphony_storage)
    action.module.configuration = {
        "api_key": "api_key",
        "base_url": "https://gmalware.ggp.glimps.re",
    }
    action.log = MagicMock()
    (symphony_storage / "sample.txt").write_text("sample")

    with (
        patch("glimps.deprecated.wait_exponential", return_value=wait_none()),
        requests_mock.Mocker() as mock,
    ):
        mock.post("https://gmalware.ggp.glimps.re/api/lite/v2/submit", exc=Timeout("read timed out"))
        assert action.run({"file": "sample.txt"}) is None

    assert mock.call_count == 5
    action.log.assert_called_once()
    assert action.log.call_args.kwargs["level"] == "error"
    assert action.log.call_args.kwargs["underlying_error"] == "read timed out"
