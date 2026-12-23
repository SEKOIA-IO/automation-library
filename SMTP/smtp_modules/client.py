import smtplib
import ssl
from collections.abc import Iterator
from contextlib import contextmanager

from smtp_modules.models import SMTPModuleConfiguration

TIMEOUT = 30


@contextmanager
def connect(configuration: SMTPModuleConfiguration) -> Iterator[smtplib.SMTP]:
    """Open an SMTP session secured and authenticated according to the module configuration."""
    if bool(configuration.username) != bool(configuration.password):
        raise ValueError("Username and password must be set together")

    context = ssl.create_default_context()
    smtp: smtplib.SMTP
    if configuration.security == "ssl":
        smtp = smtplib.SMTP_SSL(configuration.host, configuration.port, timeout=TIMEOUT, context=context)
    else:
        smtp = smtplib.SMTP(configuration.host, configuration.port, timeout=TIMEOUT)

    with smtp:
        if configuration.security == "starttls":
            smtp.starttls(context=context)
        if configuration.username and configuration.password:
            smtp.login(configuration.username, configuration.password)
        yield smtp
