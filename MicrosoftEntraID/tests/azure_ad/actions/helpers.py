from typing import Any

import requests
from kiota_abstractions.request_adapter import RequestAdapter

from microsoft_entra_id_modules.azure_ad.actions.action_base import MicrosoftGraphAction
from microsoft_entra_id_modules.azure_ad.module import AzureADConfiguration, AzureADModule


def configured_action(action: type[MicrosoftGraphAction]):
    module = AzureADModule()
    a = action(module)

    a.module.configuration = AzureADConfiguration(
        tenant_id="azefazefazegazetazeytazeyaze",
        client_id="e139c076-122f-4c2e-9d0d-azefazegazeg",
        client_secret="client_secret",
        username="username",
        password="password",
    )

    return a


class CustomRequestAdapter(RequestAdapter):
    def __init__(self, send_async: requests.Response | None = None):
        self._send_async = send_async

    def get_serialization_writer_factory(self) -> Any:
        pass

    async def send_collection_async(self, request_info: Any, parsable_factory: Any, error_map: Any) -> Any:
        pass

    async def send_collection_of_primitive_async(self, request_info: Any, response_type: Any, error_map: Any) -> Any:
        pass

    async def send_primitive_async(self, request_info: Any, response_type: str, error_map: Any) -> Any:
        pass

    async def send_no_response_content_async(self, request_info: Any, error_map: Any) -> Any:
        pass

    def enable_backing_store(self, backing_store_factory: Any) -> Any:
        pass

    async def convert_to_native_async(self, request_info: Any) -> Any:
        pass

    async def send_async(self, request_info: Any, parsable_factory: Any, error_map: Any) -> Any:
        return self._send_async
