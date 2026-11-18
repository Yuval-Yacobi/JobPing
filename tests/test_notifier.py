"""Email tests. A fake SMTP server records what would have been sent: no real email."""

import smtplib

import pytest

from jobping.messages import Message
from jobping.notifier import EmailNotifier, NotifyError


class FakeSMTP:
    """Pretends to be smtplib.SMTP and remembers every step."""

    instances: list["FakeSMTP"] = []
    fail_on: str | None = None   # name of a step that should fail

    def __init__(self, host, port, timeout):
        self.host, self.port = host, port
        self.steps: list[str] = []
        self.sent = []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.steps.append("quit")

    def _step(self, name):
        self.steps.append(name)
        if FakeSMTP.fail_on == name:
            raise smtplib.SMTPAuthenticationError(535, b"Bad credentials")

    def starttls(self, context):
        self._step("starttls")

    def login(self, user, password):
        self._step("login")
        self.login_args = (user, password)

    def send_message(self, email):
        self._step("send")
        self.sent.append(email)


@pytest.fixture(autouse=True)
def reset_fake():
    FakeSMTP.instances = []
    FakeSMTP.fail_on = None


def make_notifier() -> EmailNotifier:
    return EmailNotifier("jobping@gmail.com", "secret", "me@example.com", smtp_class=FakeSMTP)


def test_sends_plain_text_email_to_the_right_person():
    make_notifier().send(Message("[JobPing] Hi", "Hello"))

    email = FakeSMTP.instances[0].sent[0]
    assert email["From"] == "jobping@gmail.com"
    assert email["To"] == "me@example.com"
    assert email["Subject"] == "[JobPing] Hi"
    assert email.get_content_type() == "text/plain"
    assert email.get_content().strip() == "Hello"


def test_connects_to_gmail_and_encrypts_before_login():
    make_notifier().send(Message("s", "b"))

    smtp = FakeSMTP.instances[0]
    assert (smtp.host, smtp.port) == ("smtp.gmail.com", 587)
    assert smtp.steps == ["starttls", "login", "send", "quit"]   # order matters!


def test_login_failure_becomes_notify_error():
    FakeSMTP.fail_on = "login"

    with pytest.raises(NotifyError, match="could not send"):
        make_notifier().send(Message("s", "b"))


def test_from_env_reads_settings_and_removes_spaces_from_password(tmp_path, monkeypatch):
    for name in ("SMTP_USER", "SMTP_APP_PASSWORD", "ALERT_TO"):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    env.write_text("SMTP_USER=a@gmail.com\nSMTP_APP_PASSWORD=abcd efgh ijkl mnop\nALERT_TO=b@x.com\n")

    notifier = EmailNotifier.from_env(env)
    notifier._smtp_class = FakeSMTP
    notifier.send(Message("s", "b"))

    assert FakeSMTP.instances[0].login_args == ("a@gmail.com", "abcdefghijklmnop")


def test_from_env_reports_missing_settings(tmp_path, monkeypatch):
    for name in ("SMTP_USER", "SMTP_APP_PASSWORD", "ALERT_TO"):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    env.write_text("SMTP_USER=a@gmail.com\n")

    with pytest.raises(NotifyError, match="SMTP_APP_PASSWORD, ALERT_TO"):
        EmailNotifier.from_env(env)
