from smtp_modules import SMTPModule
from smtp_modules.account_validator import SMTPAccountValidator
from smtp_modules.send_email import SendEmailAction

if __name__ == "__main__":
    module = SMTPModule()
    module.register_account_validator(SMTPAccountValidator)
    module.register(SendEmailAction, "smtp_send_email")
    module.run()
