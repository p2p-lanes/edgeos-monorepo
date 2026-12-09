"""Auth logs never contain email addresses or login codes.

Recipients are logged as ``recipient_ref`` (a short hash of the normalized
address), the same reference used by the email delivery logs.
"""

import asyncio
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from loguru import logger

import app.api.auth.crud as auth_crud
from app.core.logging import recipient_ref

EMAIL = "private.person@example.com"
CODE = "424242"


@pytest.fixture
def captured_logs():
    messages: list[str] = []
    sink_id = logger.add(lambda message: messages.append(str(message)), level="DEBUG")
    yield messages
    logger.remove(sink_id)


class _FakeEmailService:
    def __init__(self, success: bool) -> None:
        self.success = success

    async def send_login_code_human(self, **_kwargs) -> bool:
        return self.success


def _send_human_code(monkeypatch, *, success: bool) -> None:
    monkeypatch.setattr(auth_crud, "generate_auth_code", lambda: CODE)
    monkeypatch.setattr(auth_crud, "is_redis_available", lambda: True)
    monkeypatch.setattr(auth_crud, "auth_code_store", MagicMock())
    monkeypatch.setattr(
        auth_crud, "get_email_service", lambda: _FakeEmailService(success)
    )
    session = MagicMock()
    session.get.return_value = None
    human = SimpleNamespace(email=EMAIL, display_name="Private Person")

    asyncio.run(
        auth_crud._send_human_code(session, tenant_id=uuid.uuid4(), human=human)
    )


def _assert_private(messages: list[str]) -> None:
    output = "".join(messages)
    assert EMAIL not in output
    assert EMAIL.split("@")[0] not in output
    assert CODE not in output


def test_send_human_code_logs_reference_not_email(monkeypatch, captured_logs):
    _send_human_code(monkeypatch, success=True)

    output = "".join(captured_logs)
    _assert_private(captured_logs)
    assert f"Auth code sent to human: {recipient_ref(EMAIL)}" in output
    assert f"Auth code stored in Redis for existing human: {recipient_ref(EMAIL)}" in (
        output
    )


def test_send_human_code_failure_logs_reference_not_email(monkeypatch, captured_logs):
    with pytest.raises(HTTPException):
        _send_human_code(monkeypatch, success=False)

    _assert_private(captured_logs)
    assert f"Failed to send auth code email to {recipient_ref(EMAIL)}" in "".join(
        captured_logs
    )
