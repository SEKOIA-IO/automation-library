from shutil import rmtree
from tempfile import mkdtemp
from unittest.mock import Mock

from pytest import fixture
from sekoia_automation import constants
from sekoia_automation.module import Module


@fixture
def credentials():
    yield {
        "type": "service_account",
        "project_id": "myproject",
        "private_key_id": "private_key_id",
        "private_key": "private_key",
        "client_email": "client_email",
        "client_id": "client_id",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
        "client_x509_cert_url": "https://www.googleapis.com/robot/v1/metadata/x509/iam.gserviceaccount.com",
    }


@fixture(autouse=True, scope="session")
def symphony_storage():
    original_storage = constants.DATA_STORAGE
    constants.DATA_STORAGE = mkdtemp()

    yield constants.DATA_STORAGE

    rmtree(constants.DATA_STORAGE)
    constants.DATA_STORAGE = original_storage


@fixture
def build_asset_connector(tmp_path, credentials):
    def build(connector_class):
        module = Module()
        module.configuration = {"credentials": credentials}
        connector = connector_class(module=module, data_path=tmp_path)
        connector.configuration = {
            "sekoia_base_url": "https://api.sekoia.io",
            "sekoia_api_key": "api-key",
            "admin_mail": "admin@example.com",
            "frequency": 86400,
            "batch_size": 1,
        }
        connector.log = Mock()
        connector.log_exception = Mock()
        return connector

    return build
