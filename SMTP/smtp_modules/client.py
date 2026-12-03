import smtplib
import ssl
from collections.abc import Iterator
from contextlib import contextmanager

from smtp_modules.models import SMTPModuleConfiguration

TIMEOUT = 30


@contextmanager
def connect(configuration: SMTPModuleConfiguration) -> Iterator[smtplib.SMTP]:
    """Open an SMTP session secured and authenticated according to the module configuration."""
    context = ssl.create_default_context()
    smtp: smtplib.SMTP
    if configuration.security == "ssl":
        smtp = smtplib.SMTP_SSL(configuration.host, configuration.port, timeout=TIMEOUT, context=context)
    else:
        smtp = smtplib.SMTP(configuration.host, configuration.port, timeout=TIMEOUT)

    with smtp:
        if configuration.security == "starttls":
            smtp.starttls(context=context)
        if configuration.username:
            smtp.login(configuration.username, configuration.password or "")
        yield smtp
