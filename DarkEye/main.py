from sekoia_automation.module import Module

from darkeye_modules.action_darkeye_search import DarkEyeSearchDomainAction, DarkEyeSearchEmailAction

if __name__ == "__main__":
    module = Module()
    module.register(DarkEyeSearchDomainAction, "darkeye_search_domain")
    module.register(DarkEyeSearchEmailAction, "darkeye_search_email")
    module.run()
