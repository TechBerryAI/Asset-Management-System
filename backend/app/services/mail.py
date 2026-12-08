from email.message import EmailMessage
import smtplib

from app.core.config import get_settings


class MailError(Exception):
    """Raised when SMTP is missing or the message cannot be sent."""


def mail_configured() -> bool:
    settings = get_settings()
    return bool(settings.smtp_user and settings.smtp_password)


def send_email(to: str, subject: str, body: str) -> None:
    settings = get_settings()
    if not mail_configured():
        raise MailError("SMTP is not configured")

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from_address
    message["To"] = to
    message.set_content(body)

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
            smtp.starttls()
            smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(message)
    except OSError as exc:
        raise MailError("Failed to send email") from exc


def send_password_reset_otp(to: str, otp: str) -> None:
    minutes = get_settings().otp_expire_minutes
    send_email(
        to=to,
        subject="Your password reset code",
        body=(
            f"Your Asset Management System reset code is {otp}. "
            f"It expires in {minutes} minutes.\n\n"
            "If you did not request this, you can ignore this email."
        ),
    )


# ---------------------------------------------------------------------------
# Vendor and workflow emails (plan item 3). The password reset above is unchanged.
# ---------------------------------------------------------------------------

from dataclasses import dataclass  # noqa: E402
from email.utils import formataddr  # noqa: E402


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    use_tls: bool
    username: str
    password: str
    from_address: str
    from_name: str = ""

    @property
    def ready(self) -> bool:
        return bool(self.host and self.from_address and (self.password or not self.username))


@dataclass(frozen=True)
class Attachment:
    filename: str
    content_type: str
    data: bytes


def split_addresses(value: str | None) -> list[str]:
    return [a.strip() for a in (value or "").replace(";", ",").split(",") if a.strip()]


def send_message(
    config: SmtpConfig,
    *,
    to: list[str],
    cc: list[str] | None,
    subject: str,
    body: str,
    attachments: list[Attachment] | None = None,
    reply_to: str | None = None,
) -> None:
    """Send one plain-text email. Raises MailError with a short reason on any failure."""
    if not config.ready:
        raise MailError("SMTP is not configured (host, sender address and SMTP_PASSWORD in backend/.env)")
    if not to:
        raise MailError("No recipient address")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = formataddr((config.from_name, config.from_address)) if config.from_name else config.from_address
    message["To"] = ", ".join(to)
    if cc:
        message["Cc"] = ", ".join(cc)
    if reply_to:
        message["Reply-To"] = reply_to
    message.set_content(body)
    for item in attachments or []:
        maintype, _, subtype = item.content_type.partition("/")
        message.add_attachment(item.data, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=item.filename)
    try:
        with smtplib.SMTP(config.host, config.port, timeout=20) as smtp:
            if config.use_tls:
                smtp.starttls()
            if config.username:
                smtp.login(config.username, config.password)
            smtp.send_message(message)
    except smtplib.SMTPAuthenticationError as exc:
        raise MailError("SMTP sign-in was refused. Check the username and SMTP_PASSWORD.") from exc
    except smtplib.SMTPRecipientsRefused as exc:
        raise MailError("The mail server refused the recipient address.") from exc
    except (OSError, smtplib.SMTPException) as exc:
        raise MailError(f"Sending failed: {type(exc).__name__}") from exc
