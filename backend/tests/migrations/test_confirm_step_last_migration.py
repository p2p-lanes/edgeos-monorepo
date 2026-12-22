"""Migration 2a3f6419e975 moves every step found after Review & Confirm to
just before it, so confirm ends up last in every flow that has one."""

import importlib.util
import uuid
from pathlib import Path
from types import ModuleType

import pytest
from sqlmodel import Session, text

from app.api.popup.models import Popups
from app.api.sales_flow.models import SalesFlows
from app.api.tenant.models import Tenants
from app.api.ticketing_step.models import TicketingSteps
from app.api.ticketing_step.ordering import StepView, find_step_after_confirm

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "app/alembic/versions/2a3f6419e975_confirm_step_last.py"
)


@pytest.fixture(scope="module")
def migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("confirm_step_last", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _step(name: str, step_type: str, order: int):
    return {"id": uuid.uuid4(), "name": name, "step_type": step_type, "order": order}


def _names(steps) -> list[str]:
    return [s["name"] for s in steps]


class TestReorderFlowSteps:
    def test_valid_flow_is_left_alone(self, migration) -> None:
        steps = [
            _step("tickets", "tickets", 0),
            _step("faqs", "faqs", 1),
            _step("confirm", "confirm", 2),
        ]
        assert migration.reorder_flow_steps(steps) is None

    def test_flow_without_confirm_is_left_alone(self, migration) -> None:
        steps = [_step("faqs", "faqs", 1), _step("tickets", "tickets", 0)]
        assert migration.reorder_flow_steps(steps) is None

    def test_steps_move_before_confirm_in_relative_order(self, migration) -> None:
        steps = [
            _step("hero", "hero", 0),
            _step("tickets", "tickets", 1),
            _step("confirm", "confirm", 2),
            _step("gallery", "gallery", 3),
            _step("merch", "merch", 4),
            _step("faqs", "faqs", 5),
            _step("confirm 2", "confirm", 6),
            _step("housing", "housing", 7),
        ]
        fixed = migration.reorder_flow_steps(list(reversed(steps)))
        assert _names(fixed) == [
            "hero",
            "tickets",
            "gallery",
            "merch",
            "faqs",
            "housing",
            "confirm",
            "confirm 2",
        ]
        renumbered = [
            StepView(id=s["id"], title=s["name"], step_type=s["step_type"], order=i)
            for i, s in enumerate(fixed)
        ]
        assert find_step_after_confirm(renumbered) is None

    def test_tie_with_confirm_counts_as_before(self, migration) -> None:
        steps = [_step("confirm", "confirm", 1), _step("merch", "merch", 1)]
        assert migration.reorder_flow_steps(steps) is None


def test_fix_flows_rewrites_orders_in_the_database(
    db: Session, tenant_a: Tenants, migration
) -> None:
    popup = Popups(
        tenant_id=tenant_a.id,
        name=f"Migration Popup {uuid.uuid4().hex[:6]}",
        slug=f"migration-popup-{uuid.uuid4().hex[:8]}",
    )
    db.add(popup)
    db.commit()
    flows = []
    for _ in range(3):
        slug = f"mig-{uuid.uuid4().hex[:8]}"
        flow = SalesFlows(
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            type="direct",
            slug=slug,
            name=slug,
        )
        db.add(flow)
        flows.append(flow)
    db.commit()
    broken, valid, no_confirm = flows

    def add(flow, title, step_type, order, template=None, enabled=True):
        db.add(
            TicketingSteps(
                tenant_id=tenant_a.id,
                popup_id=popup.id,
                sales_flow_id=flow.id,
                step_type=step_type,
                title=title,
                order=order,
                template=template,
                is_enabled=enabled,
            )
        )

    add(broken, "tickets", "tickets", 0, "ticket-select")
    add(broken, "confirm", "confirm", 1)
    add(broken, "faqs", "faqs", 2, "faqs")
    add(broken, "merch", "merch", 3, "merch-image", enabled=False)
    add(valid, "tickets", "tickets", 4, "ticket-select")
    add(valid, "confirm", "confirm", 9)
    add(no_confirm, "faqs", "faqs", 7, "faqs")
    add(no_confirm, "tickets", "tickets", 3, "ticket-select")
    db.commit()

    changed = migration.fix_flows(db.connection(), [broken.id, valid.id, no_confirm.id])
    db.commit()

    assert changed == 1

    def rows(flow):
        return db.exec(
            text(
                'SELECT title, "order" FROM ticketingsteps '
                'WHERE sales_flow_id = :f ORDER BY "order"'
            ).bindparams(f=flow.id)
        ).all()

    assert [tuple(r) for r in rows(broken)] == [
        ("tickets", 0),
        ("faqs", 1),
        ("merch", 2),
        ("confirm", 3),
    ]
    # Valid flows and flows without confirm keep their orders, gaps included.
    assert [tuple(r) for r in rows(valid)] == [("tickets", 4), ("confirm", 9)]
    assert [tuple(r) for r in rows(no_confirm)] == [("tickets", 3), ("faqs", 7)]
