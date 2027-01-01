from secuserve_modules import SecuserveModule
from secuserve_modules.account_validator import SecuserveAccountValidator
from secuserve_modules.connector_esecuremail_events import ESecuremailEventsConnector

if __name__ == "__main__":
    module = SecuserveModule()
    module.register_account_validator(SecuserveAccountValidator)
    module.register(ESecuremailEventsConnector, "collect_esecuremail_events")
    module.run()
