"""Email delivery logs never contain recipient addresses.

Recipients are logged as a short hash of the normalized address, and SMTP
errors are logged by type and code, since their message can echo the address.
"""

import asyncio
from types import SimpleNamespace

import aiosmtplib
import pytest
from loguru import logger

import app.services.email.service as service_module
from app.services.email.service import EmailService, recipient_ref

RECIPIENT = "private.person@example.com"


@pytest.fixture
def captured_logs():
    messages: list[str] = []
    sink_id = logger.add(lambda message: messages.append(str(message)), level="DEBUG")
    yield messages
    logger.remove(sink_id)


@pytest.fixture
def smtp_config(monkeypatch):
    config = SimpleNamespace(
        hostname="smtp.test",
        port=587,
        start_tls=True,
        use_tls=False,
        username=None,
        password=None,
        source="global",
    )
    monkeypatch.setattr(
        EmailService, "_resolve_smtp_config", lambda _self, _t, _db: config
    )
    monkeypatch.setattr(service_module.settings, "SENDER_EMAIL", "noreply@test")
    return config


def _deliver(to):
    return asyncio.run(
        EmailService()._deliver_smtp(to=to, subject="Hi", html_content="<p>Hi</p>")
    )


def test_recipient_ref_is_stable_and_not_the_address() -> None:
    ref = recipient_ref(RECIPIENT)
    assert RECIPIENT not in ref
    assert "@" not in ref
    assert len(ref) == 12
    assert recipient_ref(f"  {RECIPIENT.upper()} ") == ref
    assert recipient_ref([RECIPIENT, "other@example.com"]).startswith(f"{ref},")
    assert recipient_ref(None) == "none"


@pytest.mark.usefixtures("smtp_config")
def test_successful_delivery_logs_no_address(monkeypatch, captured_logs) -> None:
    async def send(_message, **_kwargs):
        return None

    monkeypatch.setattr(service_module.aiosmtplib, "send", send)

    assert _deliver(RECIPIENT) == (True, None)
    joined = "\n".join(captured_logs)
    assert "Email sent successfully" in joined
    assert recipient_ref(RECIPIENT) in joined
    assert RECIPIENT not in joined


@pytest.mark.usefixtures("smtp_config")
def test_smtp_error_logs_no_address(monkeypatch, captured_logs) -> None:
    async def send(_message, **_kwargs):
        raise aiosmtplib.SMTPRecipientRefused(550, "no such user", RECIPIENT)

    monkeypatch.setattr(service_module.aiosmtplib, "send", send)

    success, error = _deliver([RECIPIENT])
    assert success is False
    # The full error is still returned to the caller for the email log.
    assert error
    joined = "\n".join(captured_logs)
    assert "SMTPRecipientRefused (code 550)" in joined
    assert RECIPIENT not in joined


@pytest.mark.usefixtures("smtp_config")
def test_unexpected_error_logs_no_address(monkeypatch, captured_logs) -> None:
    async def send(_message, **_kwargs):
        raise ValueError(f"bad address {RECIPIENT}")

    monkeypatch.setattr(service_module.aiosmtplib, "send", send)

    assert _deliver(RECIPIENT)[0] is False
    joined = "\n".join(captured_logs)
    assert "ValueError" in joined
    assert RECIPIENT not in joined
