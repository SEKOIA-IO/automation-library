from sekoia_automation.module import Module

from opencti_modules.models import OpenCTIModuleConfiguration


class OpenCTIModule(Module):
    configuration: OpenCTIModuleConfiguration
