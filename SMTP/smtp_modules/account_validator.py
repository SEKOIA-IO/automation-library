import smtplib

from sekoia_automation.account_validator import AccountValidator

from smtp_modules import SMTPModule
from smtp_modules.client import connect


class SMTPAccountValidator(AccountValidator):
    module: SMTPModule

    def validate(self) -> bool:
        try:
            with connect(self.module.configuration):
                return True
        # ValueError covers non-ASCII credentials rejected by smtplib
        except (smtplib.SMTPException, OSError, ValueError) as error:
            self.error(f"Failed to connect to the SMTP server: {error}")
            return False
