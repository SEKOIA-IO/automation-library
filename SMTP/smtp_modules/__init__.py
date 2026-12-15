from sekoia_automation.module import Module

from smtp_modules.models import SMTPModuleConfiguration


class SMTPModule(Module):
    configuration: SMTPModuleConfiguration
