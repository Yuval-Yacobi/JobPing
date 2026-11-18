"""Sends JobPing's messages (ADR-003).

`Notifier` is the template; `EmailNotifier` sends through Gmail.
A WhatsApp or Telegram notifier could be added later as another class.
"""

import os
import smtplib
import ssl
from abc import ABC, abstractmethod
from email.message import EmailMessage
from pathlib import Path

from dotenv import load_dotenv

from jobping.messages import Message

GMAIL_HOST = "smtp.gmail.com"
GMAIL_PORT = 587        # the port for STARTTLS (upgrade to an encrypted connection)
TIMEOUT_SECONDS = 30
REQUIRED_SETTINGS = ("SMTP_USER", "SMTP_APP_PASSWORD", "ALERT_TO")


class NotifyError(Exception):
    """A message could not be sent."""


class Notifier(ABC):
    @abstractmethod
    def send(self, message: Message) -> None:
        """Send one message. Raise NotifyError on failure."""


class EmailNotifier(Notifier):
    def __init__(
        self,
        user: str,
        app_password: str,
        to: str,
        *,
        host: str = GMAIL_HOST,
        port: int = GMAIL_PORT,
        smtp_class: type[smtplib.SMTP] = smtplib.SMTP,
    ) -> None:
        self._user = user
        self._app_password = app_password
        self._to = to
        self._host = host
        self._port = port
        self._smtp_class = smtp_class   # replaced by a fake in tests

    @classmethod
    def from_env(cls, env_file: str | Path = ".env") -> "EmailNotifier":
        """Read the settings from the .env file (secrets never live in code, NFR-6)."""
        load_dotenv(env_file)
        missing = [name for name in REQUIRED_SETTINGS if not os.environ.get(name)]
        if missing:
            raise NotifyError(f"missing settings in {env_file}: {', '.join(missing)}")
        return cls(
            user=os.environ["SMTP_USER"],
            # Google shows the App Password with spaces ("abcd efgh ..."); remove them.
            app_password=os.environ["SMTP_APP_PASSWORD"].replace(" ", ""),
            to=os.environ["ALERT_TO"],
        )

    def send(self, message: Message) -> None:
        email = EmailMessage()
        email["From"] = self._user
        email["To"] = self._to
        email["Subject"] = message.subject
        email.set_content(message.body)          # plain text (ADR-003)

        try:
            with self._smtp_class(self._host, self._port, timeout=TIMEOUT_SECONDS) as smtp:
                smtp.starttls(context=ssl.create_default_context())   # encrypt first...
                smtp.login(self._user, self._app_password)            # ...then log in
                smtp.send_message(email)
        except (smtplib.SMTPException, OSError) as error:
            # OSError covers network problems (no internet, timeout).
            raise NotifyError(f"could not send email: {error}") from error


if __name__ == "__main__":
    # Manual check:  .venv\Scripts\python.exe -m jobping.notifier
    notifier = EmailNotifier.from_env()
    notifier.send(Message(
        subject="[JobPing] Test email",
        body="If you can read this, JobPing can send you emails.\n\n-- JobPing",
    ))
    print("Test email sent. Check your inbox (and the spam folder).")
