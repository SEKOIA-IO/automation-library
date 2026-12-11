import mimetypes
import smtplib
from email import policy
from email.message import EmailMessage
from email.utils import formatdate, getaddresses, make_msgid, parseaddr
from pathlib import Path, PurePosixPath
from typing import Any

from sekoia_automation.action import Action

from smtp_modules import SMTPModule
from smtp_modules.client import connect


class SendEmailAction(Action):
    module: SMTPModule

    def run(self, arguments: dict[str, Any]) -> dict[str, Any] | None:
        to: list[str] = arguments["to"]
        cc: list[str] = arguments.get("cc") or []
        bcc: list[str] = arguments.get("bcc") or []

        # ValueError covers CR/LF in headers, invalid attachments and non-ASCII credentials
        try:
            message = self._build_message(arguments, to, cc)
            # Envelope takes bare mailboxes: display names stay in headers and must not trigger SMTPUTF8.
            # Bcc recipients only go in the envelope, never in the headers
            recipients = list(dict.fromkeys(address for _, address in getaddresses(to + cc + bcc)))
            with connect(self.module.configuration) as smtp:
                refused = smtp.send_message(message, to_addrs=recipients)
        except (smtplib.SMTPException, OSError, ValueError) as error:
            self.error(f"Failed to send the email: {error}")
            return None

        if refused:
            self.log(f"Some recipients were refused: {', '.join(refused)}", level="warning")

        return {"message_id": message["Message-ID"], "refused_recipients": sorted(refused)}

    def _build_message(self, arguments: dict[str, Any], to: list[str], cc: list[str]) -> EmailMessage:
        sender = self.module.configuration.sender
        # 7bit makes text parts quoted-printable/base64: smtplib never negotiates 8BITMIME for ASCII envelopes
        message = EmailMessage(policy=policy.default.clone(cte_type="7bit"))
        message["From"] = sender
        message["To"] = ", ".join(to)
        if cc:
            message["Cc"] = ", ".join(cc)
        message["Subject"] = arguments["subject"]
        message["Date"] = formatdate(localtime=True)
        # Sender domain avoids leaking the container hostname
        message["Message-ID"] = make_msgid(domain=parseaddr(sender)[1].rpartition("@")[2] or None)
        message.set_content(arguments["body"])
        if html := arguments.get("html"):
            message.add_alternative(html, subtype="html")

        for path in arguments.get("attachments") or []:
            attachment = self._attachment_path(path)
            content_type, encoding = mimetypes.guess_type(attachment.name)
            # Compressed files (e.g. .gz) must not be labelled with their inner type
            if encoding or not content_type:
                content_type = "application/octet-stream"
            maintype, _, subtype = content_type.partition("/")
            message.add_attachment(
                attachment.read_bytes(), maintype=maintype, subtype=subtype, filename=attachment.name
            )

        return message

    def _attachment_path(self, path: str) -> Path:
        """Resolve an attachment path, which must stay inside the playbook storage (local or S3)."""
        not_found = ValueError(f"Attachment not found in the playbook storage: {path}")
        relative = PurePosixPath(path)
        if relative.is_absolute() or ".." in relative.parts:
            raise not_found
        attachment = self.data_path / path
        try:
            # Local storage only: refuse symlinks pointing outside the storage
            if not attachment.resolve().is_relative_to(self.data_path.resolve()):
                raise not_found
        except NotImplementedError:
            pass  # S3 paths have no resolve() and no symlinks
        if not attachment.is_file():
            raise not_found
        return attachment
