"""Frequently called handlers must stay sync.

They make blocking database calls. As coroutines they would run on the event
loop and stall every other request served by the same worker; as plain
functions FastAPI runs them in its threadpool.
"""

import importlib
import inspect

import pytest

HOT_HANDLERS = {
    "app.api.application.router": ["list_applications"],
    "app.api.attendee.router": ["list_attendees"],
    "app.api.audit_log.router": ["list_audit_logs"],
    "app.api.event.router": [
        "get_portal_event",
        "get_portal_event_admin_notes",
        "list_events",
        "list_portal_events",
        "list_public_calendar",
    ],
    "app.api.event_participant.router": ["list_participants"],
    "app.api.group.router": ["get_group"],
    "app.api.human.router": ["get_current_human_info", "list_humans"],
    "app.api.payment.router": ["list_payments"],
    "app.api.product.router": ["list_products"],
    "app.api.tenant.router": ["get_tenant_by_domain"],
}


@pytest.mark.parametrize(
    ("module", "name"),
    [(module, name) for module, names in HOT_HANDLERS.items() for name in names],
)
def test_hot_handler_runs_in_the_threadpool(module: str, name: str) -> None:
    handler = getattr(importlib.import_module(module), name)
    assert not inspect.iscoroutinefunction(handler)
