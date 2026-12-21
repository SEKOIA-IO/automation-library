from microsoft_entra_id_modules.azure_ad.account_validator import AzureADAccountValidator
from microsoft_entra_id_modules.azure_ad.actions.action_delete_app import DeleteApplicationAction
from microsoft_entra_id_modules.azure_ad.actions.action_disable_user import DisableUserAction
from microsoft_entra_id_modules.azure_ad.actions.action_enable_user import EnableUserAction
from microsoft_entra_id_modules.azure_ad.actions.action_get_signins import GetSignInsAction
from microsoft_entra_id_modules.azure_ad.actions.action_get_user import GetUserAction
from microsoft_entra_id_modules.azure_ad.actions.action_get_user_authentication_methods import (
    GetUserAuthenticationMethodsAction,
)
from microsoft_entra_id_modules.azure_ad.actions.action_reset_user_password import ResetUserPasswordAction
from microsoft_entra_id_modules.azure_ad.actions.action_reset_user_password_v2 import ResetUserPasswordActionV2
from microsoft_entra_id_modules.azure_ad.actions.action_revoke_signin import RevokeSignInsSessionsAction
from microsoft_entra_id_modules.azure_ad.asset_connector.user_assets import EntraIDAssetConnector
from microsoft_entra_id_modules.azure_ad.connector_entraid_graph_api import MicrosoftEntraIdGraphApiConnector
from microsoft_entra_id_modules.azure_ad.module import AzureADModule

if __name__ == "__main__":
    module = AzureADModule()
    module.register_account_validator(AzureADAccountValidator)
    module.register(EntraIDAssetConnector, "entra_id_asset_connector")
    module.register(GetSignInsAction, "GetSignInsAction")
    module.register(EnableUserAction, "EnableUserAction")
    module.register(DisableUserAction, "DisableUserAction")
    module.register(GetUserAuthenticationMethodsAction, "GetUserAuthenticationMethodsAction")
    module.register(GetUserAction, "GetUserAction")
    module.register(ResetUserPasswordAction, "ResetUserPasswordAction")
    module.register(ResetUserPasswordActionV2, "ResetUserPasswordActionV2")
    module.register(DeleteApplicationAction, "DeleteApplicationAction")
    module.register(RevokeSignInsSessionsAction, "RevokeSignInsSessionsAction")
    module.register(MicrosoftEntraIdGraphApiConnector, "entraid_graph_api_connector")
    module.run()
