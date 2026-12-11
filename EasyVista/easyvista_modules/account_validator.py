from sekoia_automation.account_validator import AccountValidator

from easyvista_modules.action_base import EasyVistaHttpMixin


class EasyVistaAccountValidator(EasyVistaHttpMixin, AccountValidator):
    def error(self, message: str) -> None:
        # Every failure reported by EasyVistaHttpMixin is logged and shown on the account form
        self.log(message=message, level="error")
        super().error(message)

    def validate(self) -> bool:
        # Reads one asset: the EasyVista Devices asset connector only calls GET /assets
        self.log(message="Validating EasyVista credentials on GET /assets", level="info")
        if self.get("/assets", params={"max_rows": 1, "fields": "asset_id"}) is None:
            return False
        self.log(message="EasyVista credentials validated: the account can read assets", level="info")
        return True
