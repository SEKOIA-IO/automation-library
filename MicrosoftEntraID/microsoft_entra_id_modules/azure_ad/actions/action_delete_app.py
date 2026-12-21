from kiota_abstractions.base_request_configuration import RequestConfiguration
from kiota_abstractions.default_query_parameters import QueryParameters
from kiota_abstractions.native_response_handler import NativeResponseHandler
from kiota_http.middleware.options import ResponseHandlerOption

from microsoft_entra_id_modules.azure_ad.actions.action_base import (
    ApplicationArguments,
    MicrosoftGraphAction,
)


class DeleteApplicationAction(MicrosoftGraphAction):
    name = "Delete application"
    description = (
        "Delete an application object. Requires the Application.ReadWrite.OwnedBy or Application.ReadWrite.All."
    )

    async def query_delete_app(self, application_id, req_conf):
        return await self.client.applications.by_application_id(application_id).delete(request_configuration=req_conf)

    async def run(self, arguments: ApplicationArguments):
        request_configuration: RequestConfiguration[QueryParameters] = RequestConfiguration(
            options=[ResponseHandlerOption(NativeResponseHandler())],
        )

        response = await self.query_delete_app(arguments.objectId, request_configuration)

        response.raise_for_status()
