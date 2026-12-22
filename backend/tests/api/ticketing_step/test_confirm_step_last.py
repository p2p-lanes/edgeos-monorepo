"""Review & Confirm is always the last step of its sales flow.

The confirm step is where the buyer pays, so anything after it would never
be reached before payment. Create places a step that would land after
confirm right before it instead; PATCH of `order` and the atomic reorder
endpoint reject a final order that breaks the rule; copy-to-flow validates
the source.
"""

import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.popup.models import Popups
from app.api.sales_flow.models import SalesFlows
from app.api.tenant.models import Tenants
from app.api.ticketing_step.constants import DEFAULT_TICKETING_STEPS
from app.api.ticketing_step.crud import ticketing_steps_crud
from app.api.ticketing_step.models import TicketingSteps
from app.api.ticketing_step.ordering import (
    MAX_STEPS_PER_FLOW,
    StepView,
    confirm_last_order,
    find_step_after_confirm,
    lock_flow_steps,
    place_new_step,
    validate_confirm_step_last,
    validate_flow_with_changes,
)

STEPS_URL = "/api/v1/ticketing-steps"


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _view(step_type: str, order: int, title: str | None = None) -> StepView:
    return StepView(
        id=uuid.uuid4(), title=title or step_type, step_type=step_type, order=order
    )


def _make_popup(db: Session, tenant: Tenants) -> Popups:
    popup = Popups(
        tenant_id=tenant.id,
        name=f"Confirm Last Popup {uuid.uuid4().hex[:6]}",
        slug=f"confirm-last-{uuid.uuid4().hex[:8]}",
    )
    db.add(popup)
    db.commit()
    db.refresh(popup)
    return popup


def _make_flow(db: Session, popup: Popups) -> SalesFlows:
    slug = f"flow-{uuid.uuid4().hex[:8]}"
    flow = SalesFlows(
        tenant_id=popup.tenant_id,
        popup_id=popup.id,
        type="direct",
        slug=slug,
        name=slug,
    )
    db.add(flow)
    db.commit()
    db.refresh(flow)
    return flow


def _make_step(
    db: Session,
    flow: SalesFlows,
    *,
    step_type: str,
    order: int,
    template: str | None = None,
    title: str | None = None,
    is_enabled: bool = True,
) -> TicketingSteps:
    step = TicketingSteps(
        tenant_id=flow.tenant_id,
        popup_id=flow.popup_id,
        sales_flow_id=flow.id,
        step_type=step_type,
        title=title or step_type,
        order=order,
        template=template,
        is_enabled=is_enabled,
        protected=step_type == "confirm",
    )
    db.add(step)
    db.commit()
    db.refresh(step)
    return step


def _fill(db: Session, flow: SalesFlows, count: int) -> None:
    """Give `flow` `count` steps ending in Review & Confirm, in one commit."""
    for index in range(count - 1):
        db.add(
            TicketingSteps(
                tenant_id=flow.tenant_id,
                popup_id=flow.popup_id,
                sales_flow_id=flow.id,
                step_type=f"info-{index}",
                title=f"Info {index}",
                order=index,
                template="rich-text",
            )
        )
    db.add(
        TicketingSteps(
            tenant_id=flow.tenant_id,
            popup_id=flow.popup_id,
            sales_flow_id=flow.id,
            step_type="confirm",
            title="Review",
            order=count - 1,
            protected=True,
        )
    )
    db.commit()


def _rows(db: Session, flow: SalesFlows) -> list[tuple[str, int]]:
    db.expire_all()
    steps, _ = ticketing_steps_crud.find_by_flow(db, flow.id)
    return [(s.title, s.order) for s in steps]


def _order(db: Session, flow: SalesFlows) -> list[str]:
    return [title for title, _ in _rows(db, flow)]


@pytest.fixture
def flow_a(db: Session, tenant_a: Tenants) -> SalesFlows:
    return _make_flow(db, _make_popup(db, tenant_a))


# ---------------------------------------------------------------------------
# Validator
# ---------------------------------------------------------------------------


class TestValidator:
    def test_steps_before_confirm_are_valid(self) -> None:
        validate_confirm_step_last(
            [_view("faqs", 0), _view("tickets", 1), _view("confirm", 2)]
        )

    @pytest.mark.parametrize(
        "step_type", ["faqs", "hero", "tickets", "housing", "buyer", "custom"]
    )
    def test_any_step_after_confirm_is_rejected(self, step_type: str) -> None:
        steps = [_view("confirm", 0), _view(step_type, 1, title="Late step")]
        with pytest.raises(HTTPException) as exc:
            validate_confirm_step_last(steps)
        assert exc.value.status_code == 422
        assert exc.value.detail == (
            "Review & Confirm must be the last step. "
            "Move 'Late step' before Review & Confirm."
        )

    def test_flow_without_confirm_is_unconstrained(self) -> None:
        validate_confirm_step_last([_view("faqs", 0), _view("tickets", 1)])

    def test_equal_order_puts_confirm_last(self) -> None:
        validate_confirm_step_last([_view("confirm", 3), _view("tickets", 3)])

    def test_reports_first_step_after_first_confirm(self) -> None:
        first = _view("faqs", 2, title="FAQs")
        steps = [
            _view("confirm", 1),
            first,
            _view("housing", 4),
            _view("confirm", 5, title="Second confirm"),
        ]
        assert find_step_after_confirm(steps) is first

    def test_extra_confirm_step_is_not_a_violation(self) -> None:
        validate_confirm_step_last([_view("confirm", 0), _view("confirm", 1)])

    def test_default_steps_satisfy_the_rule(self) -> None:
        validate_confirm_step_last(
            [_view(d["step_type"], d["order"]) for d in DEFAULT_TICKETING_STEPS]
        )

    def test_confirm_last_order_moves_steps_keeping_relative_order(self) -> None:
        steps = [
            _view("tickets", 0, "tickets"),
            _view("confirm", 1, "confirm"),
            _view("faqs", 2, "faqs"),
            _view("confirm", 3, "confirm 2"),
            _view("merch", 4, "merch"),
        ]
        fixed = confirm_last_order(reversed(steps))
        assert fixed is not None
        assert [s.title for s in fixed] == [
            "tickets",
            "faqs",
            "merch",
            "confirm",
            "confirm 2",
        ]

    def test_confirm_last_order_leaves_valid_flows_alone(self) -> None:
        assert confirm_last_order([_view("tickets", 0), _view("confirm", 1)]) is None
        assert confirm_last_order([_view("faqs", 0), _view("tickets", 1)]) is None


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------


class TestCreate:
    def _create(self, client, token, flow, **body):
        return client.post(
            STEPS_URL,
            headers=_headers(token),
            json={
                "popup_id": str(flow.popup_id),
                "sales_flow_id": str(flow.id),
                "title": body.pop("title", "New step"),
                **body,
            },
        )

    @pytest.mark.parametrize(
        "step_type,template,is_enabled",
        [
            ("faqs", "faqs", True),
            ("merch", "merch-image", True),
            ("merch", "merch-image", False),
        ],
    )
    def test_step_appended_after_confirm_lands_before_it(
        self,
        client: TestClient,
        db: Session,
        flow_a,
        admin_token_tenant_a,
        step_type: str,
        template: str,
        is_enabled: bool,
    ) -> None:
        """What API-key and assistant callers do: append with max+1."""
        _make_step(db, flow_a, step_type="tickets", order=2, template="ticket-select")
        _make_step(db, flow_a, step_type="confirm", order=5, title="Review")
        response = self._create(
            client,
            admin_token_tenant_a,
            flow_a,
            title="New",
            step_type=step_type,
            template=template,
            order=6,
            is_enabled=is_enabled,
        )
        assert response.status_code == 201, response.text
        assert response.json()["order"] == 1
        assert _rows(db, flow_a) == [("tickets", 0), ("New", 1), ("Review", 2)]

    def test_step_created_before_confirm_is_untouched(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a
    ) -> None:
        _make_step(db, flow_a, step_type="tickets", order=2, template="ticket-select")
        _make_step(db, flow_a, step_type="confirm", order=5, title="Review")
        response = self._create(
            client,
            admin_token_tenant_a,
            flow_a,
            title="FAQs",
            step_type="faqs",
            template="faqs",
            order=3,
        )
        assert response.status_code == 201, response.text
        # Orders, gaps included, are kept when nothing has to move.
        assert _rows(db, flow_a) == [("tickets", 2), ("FAQs", 3), ("Review", 5)]

    def test_step_at_confirm_order_is_untouched(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a
    ) -> None:
        """What the backoffice does: insert at confirm's order, then bump it."""
        _make_step(db, flow_a, step_type="confirm", order=1, title="Review")
        response = self._create(
            client,
            admin_token_tenant_a,
            flow_a,
            title="Merch",
            step_type="merch",
            template="merch-image",
            order=1,
        )
        assert response.status_code == 201, response.text
        assert _rows(db, flow_a) == [("Merch", 1), ("Review", 1)]

    def test_confirm_step_created_first_goes_last(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a
    ) -> None:
        _make_step(db, flow_a, step_type="tickets", order=0, template="ticket-select")
        _make_step(db, flow_a, step_type="faqs", order=1, template="faqs")
        response = self._create(
            client,
            admin_token_tenant_a,
            flow_a,
            title="Review",
            step_type="confirm",
            order=0,
        )
        assert response.status_code == 201, response.text
        assert _rows(db, flow_a) == [("tickets", 0), ("faqs", 1), ("Review", 2)]

    def test_other_tenant_cannot_create_in_flow(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_b
    ) -> None:
        _make_step(db, flow_a, step_type="confirm", order=0, title="Review")
        response = self._create(
            client, admin_token_tenant_b, flow_a, step_type="faqs", order=1
        )
        assert response.status_code == 404
        assert _rows(db, flow_a) == [("Review", 0)]

    def test_flow_at_the_step_cap_rejects_another_step(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a
    ) -> None:
        _fill(db, flow_a, MAX_STEPS_PER_FLOW)
        response = self._create(
            client,
            admin_token_tenant_a,
            flow_a,
            step_type="faqs",
            template="faqs",
            order=MAX_STEPS_PER_FLOW,
        )
        assert response.status_code == 422
        assert f"at most {MAX_STEPS_PER_FLOW} steps" in response.json()["detail"]
        assert len(_rows(db, flow_a)) == MAX_STEPS_PER_FLOW

    def test_flow_just_below_the_step_cap_accepts_its_last_step(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a
    ) -> None:
        _fill(db, flow_a, MAX_STEPS_PER_FLOW - 1)
        response = self._create(
            client,
            admin_token_tenant_a,
            flow_a,
            step_type="faqs",
            template="faqs",
            order=MAX_STEPS_PER_FLOW,
        )
        assert response.status_code == 201, response.text
        assert len(_rows(db, flow_a)) == MAX_STEPS_PER_FLOW
        assert _order(db, flow_a)[-1] == "Review"


# ---------------------------------------------------------------------------
# PATCH
# ---------------------------------------------------------------------------


class TestPatch:
    def _patch(self, client, token, step, **body):
        return client.patch(
            f"{STEPS_URL}/{step.id}", headers=_headers(token), json=body
        )

    @pytest.mark.parametrize(
        "step_type,template",
        [("tickets", "ticket-select"), ("faqs", "faqs")],
    )
    def test_moving_a_step_after_confirm_is_rejected(
        self,
        client: TestClient,
        db: Session,
        flow_a,
        admin_token_tenant_a,
        step_type: str,
        template: str,
    ) -> None:
        step = _make_step(
            db, flow_a, step_type=step_type, order=0, template=template, title="Mv"
        )
        _make_step(db, flow_a, step_type="confirm", order=1)
        response = self._patch(client, admin_token_tenant_a, step, order=2)
        assert response.status_code == 422
        assert response.json()["detail"] == (
            "Review & Confirm must be the last step. Move 'Mv' before Review & Confirm."
        )
        db.refresh(step)
        assert step.order == 0

    def test_moving_a_step_within_the_flow_is_accepted(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a
    ) -> None:
        _make_step(db, flow_a, step_type="tickets", order=0, template="ticket-select")
        faqs = _make_step(db, flow_a, step_type="faqs", order=1, template="faqs")
        _make_step(db, flow_a, step_type="confirm", order=5)
        response = self._patch(client, admin_token_tenant_a, faqs, order=-1)
        assert response.status_code == 200, response.text

    def test_moving_confirm_off_the_end_is_rejected(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a
    ) -> None:
        _make_step(db, flow_a, step_type="faqs", order=1, template="faqs")
        confirm = _make_step(db, flow_a, step_type="confirm", order=2)
        response = self._patch(client, admin_token_tenant_a, confirm, order=0)
        assert response.status_code == 422
        db.refresh(confirm)
        assert confirm.order == 2

    @pytest.mark.parametrize(
        "body", [{"template": "merch-image"}, {"is_enabled": False}, {"title": "X"}]
    )
    def test_non_order_changes_are_not_validated(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a, body
    ) -> None:
        """Only `order` moves a step; a legacy row after confirm can still be
        edited in place."""
        _make_step(db, flow_a, step_type="confirm", order=0)
        info = _make_step(db, flow_a, step_type="info", order=1, template="rich-text")
        response = self._patch(client, admin_token_tenant_a, info, **body)
        assert response.status_code == 200, response.text


# ---------------------------------------------------------------------------
# Reorder
# ---------------------------------------------------------------------------


class TestReorder:
    def _seed(self, db: Session, flow: SalesFlows) -> dict[str, TicketingSteps]:
        return {
            "tickets": _make_step(
                db,
                flow,
                step_type="tickets",
                order=0,
                template="ticket-select",
                title="tickets",
            ),
            "merch": _make_step(
                db,
                flow,
                step_type="merch",
                order=1,
                template="merch-image",
                title="merch",
            ),
            "faqs": _make_step(
                db, flow, step_type="faqs", order=2, template="faqs", title="faqs"
            ),
            "confirm": _make_step(db, flow, step_type="confirm", order=3),
        }

    def _reorder(self, client, token, flow, ids, popup_id=None):
        return client.post(
            f"{STEPS_URL}/reorder",
            headers=_headers(token),
            json={
                "popup_id": str(popup_id or flow.popup_id),
                "sales_flow_id": str(flow.id),
                "step_ids": [str(i) for i in ids],
            },
        )

    def test_reorders_atomically(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a
    ) -> None:
        steps = self._seed(db, flow_a)
        new = ["faqs", "merch", "tickets", "confirm"]
        response = self._reorder(
            client, admin_token_tenant_a, flow_a, [steps[k].id for k in new]
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert [s["title"] for s in body["results"]] == new
        assert [s["order"] for s in body["results"]] == [0, 1, 2, 3]
        assert body["paging"]["total"] == 4
        assert _order(db, flow_a) == new

    @pytest.mark.parametrize("late", ["merch", "faqs"])
    def test_step_after_confirm_is_rejected_and_nothing_changes(
        self,
        client: TestClient,
        db: Session,
        flow_a,
        admin_token_tenant_a,
        late: str,
    ) -> None:
        steps = self._seed(db, flow_a)
        before = _rows(db, flow_a)
        new = [k for k in ("tickets", "merch", "faqs") if k != late]
        new += ["confirm", late]
        response = self._reorder(
            client, admin_token_tenant_a, flow_a, [steps[k].id for k in new]
        )
        assert response.status_code == 422
        assert f"Move '{late}' before Review & Confirm" in response.json()["detail"]
        assert _rows(db, flow_a) == before

    @pytest.mark.parametrize("variant", ["missing", "duplicate", "foreign", "unknown"])
    def test_step_ids_must_be_exactly_the_flow(
        self,
        client: TestClient,
        db: Session,
        flow_a,
        admin_token_tenant_a,
        variant: str,
    ) -> None:
        steps = self._seed(db, flow_a)
        ids = [s.id for s in steps.values()]
        if variant == "missing":
            ids = ids[:-1]
        elif variant == "duplicate":
            ids = [*ids, ids[0]]
        elif variant == "foreign":
            other_flow = _make_flow(
                db, _make_popup(db, db.get(Tenants, flow_a.tenant_id))
            )
            other = _make_step(db, other_flow, step_type="faqs", order=0)
            ids = [*ids[:-1], other.id]
        else:
            ids = [*ids[:-1], uuid.uuid4()]
        response = self._reorder(client, admin_token_tenant_a, flow_a, ids)
        assert response.status_code == 422
        assert "exactly once" in response.json()["detail"]

    def test_flow_of_another_popup_is_404(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a
    ) -> None:
        steps = self._seed(db, flow_a)
        other_popup = _make_popup(db, db.get(Tenants, flow_a.tenant_id))
        response = self._reorder(
            client,
            admin_token_tenant_a,
            flow_a,
            [s.id for s in steps.values()],
            popup_id=other_popup.id,
        )
        assert response.status_code == 404

    def test_other_tenant_cannot_reorder(
        self,
        client: TestClient,
        db: Session,
        flow_a,
        admin_token_tenant_b,
    ) -> None:
        steps = self._seed(db, flow_a)
        before = _order(db, flow_a)
        new = ["faqs", "merch", "tickets", "confirm"]
        response = self._reorder(
            client, admin_token_tenant_b, flow_a, [steps[k].id for k in new]
        )
        assert response.status_code == 404
        assert _order(db, flow_a) == before

    def test_viewer_cannot_reorder(
        self, client: TestClient, db: Session, flow_a, viewer_token_tenant_a
    ) -> None:
        steps = self._seed(db, flow_a)
        response = self._reorder(
            client, viewer_token_tenant_a, flow_a, [s.id for s in steps.values()]
        )
        assert response.status_code == 403


# ---------------------------------------------------------------------------
# Copy to flow
# ---------------------------------------------------------------------------


class TestCopyToFlow:
    def _copy(self, client, token, source, target):
        return client.post(
            f"{STEPS_URL}/copy-to-flow/{target.id}",
            headers=_headers(token),
            json={"source_flow_id": str(source.id)},
        )

    def test_valid_source_is_copied_in_order(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a
    ) -> None:
        _make_step(db, flow_a, step_type="tickets", order=0, template="ticket-select")
        _make_step(db, flow_a, step_type="faqs", order=1, template="faqs")
        _make_step(db, flow_a, step_type="confirm", order=2)
        target = _make_flow(db, db.get(Popups, flow_a.popup_id))
        response = self._copy(client, admin_token_tenant_a, flow_a, target)
        assert response.status_code == 200, response.text
        assert _order(db, target) == ["tickets", "faqs", "confirm"]

    @pytest.mark.parametrize(
        "step_type,template", [("merch", "merch-image"), ("faqs", "faqs")]
    )
    def test_invalid_source_is_rejected_and_target_untouched(
        self,
        client: TestClient,
        db: Session,
        flow_a,
        admin_token_tenant_a,
        step_type: str,
        template: str,
    ) -> None:
        _make_step(db, flow_a, step_type="confirm", order=0)
        _make_step(db, flow_a, step_type=step_type, order=1, template=template)
        target = _make_flow(db, db.get(Popups, flow_a.popup_id))
        _make_step(db, target, step_type="confirm", order=0, title="Target confirm")
        response = self._copy(client, admin_token_tenant_a, flow_a, target)
        assert response.status_code == 422
        assert _order(db, target) == ["Target confirm"]

    def test_source_over_the_step_cap_is_rejected_and_target_untouched(
        self, client: TestClient, db: Session, flow_a, admin_token_tenant_a
    ) -> None:
        # Only reachable through data written before the cap existed.
        _fill(db, flow_a, MAX_STEPS_PER_FLOW + 1)
        target = _make_flow(db, db.get(Popups, flow_a.popup_id))
        _make_step(db, target, step_type="confirm", order=0, title="Target confirm")
        response = self._copy(client, admin_token_tenant_a, flow_a, target)
        assert response.status_code == 422
        assert _order(db, target) == ["Target confirm"]


# ---------------------------------------------------------------------------
# Concurrency: the flow mutex and fresh reads
# ---------------------------------------------------------------------------


def _assert_flow_locked(test_engine, flow_id: uuid.UUID) -> None:
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    with test_engine.connect() as other:
        with pytest.raises(OperationalError, match="could not obtain lock"):
            other.execute(
                text(
                    "SELECT id FROM sales_flows WHERE id = :id FOR NO KEY UPDATE NOWAIT"
                ),
                {"id": flow_id},
            )
        other.rollback()


class TestFlowLock:
    def test_flow_row_is_locked_without_blocking_key_share(
        self, db: Session, test_engine, flow_a
    ) -> None:
        """Writes that check or fix the order serialize on the sales_flows row
        (covering steps inserted concurrently and empty flows), but inserts
        that merely reference the flow (FOR KEY SHARE) are not blocked."""
        from sqlalchemy import text

        lock_flow_steps(db, flow_a.id)
        try:
            _assert_flow_locked(test_engine, flow_a.id)
            with test_engine.connect() as other:
                other.execute(
                    text(
                        "SELECT id FROM sales_flows WHERE id = :id FOR KEY SHARE NOWAIT"
                    ),
                    {"id": flow_a.id},
                )
                other.rollback()
        finally:
            db.rollback()

    def test_place_new_step_holds_the_flow_lock(
        self, db: Session, test_engine, flow_a
    ) -> None:
        _make_step(db, flow_a, step_type="confirm", order=0, title="Review")
        step = TicketingSteps(
            tenant_id=flow_a.tenant_id,
            popup_id=flow_a.popup_id,
            sales_flow_id=flow_a.id,
            step_type="faqs",
            title="FAQs",
            order=1,
        )
        try:
            place_new_step(db, step)
            _assert_flow_locked(test_engine, flow_a.id)
            assert step.order == 0
        finally:
            db.rollback()

    def test_steps_are_refreshed_from_the_database(
        self, db: Session, test_engine, flow_a
    ) -> None:
        """A step the session loaded before another transaction changed it is
        validated with the committed values, not the stale copy."""
        from sqlalchemy import text

        merch = _make_step(
            db, flow_a, step_type="merch", order=0, template="merch-image"
        )
        _make_step(db, flow_a, step_type="confirm", order=1)
        assert merch.order == 0
        with test_engine.begin() as other:
            other.execute(
                text('UPDATE ticketingsteps SET "order" = 5 WHERE id = :id'),
                {"id": merch.id},
            )
        try:
            steps = lock_flow_steps(db, flow_a.id)
            assert merch in steps
            assert merch.order == 5
            with pytest.raises(HTTPException):
                validate_flow_with_changes(db, flow_a.id)
        finally:
            db.rollback()

    def test_copy_takes_the_target_flow_lock_before_replacing_its_steps(
        self, db: Session, test_engine, flow_a, monkeypatch
    ) -> None:
        """copy-to-flow serializes with other writes on the target flow: it
        takes the target's lock before deleting its steps, and still replaces
        them with the source's."""
        import app.api.ticketing_step.crud as crud_module

        _make_step(db, flow_a, step_type="tickets", order=0, template="ticket-select")
        _make_step(db, flow_a, step_type="faqs", order=1, template="faqs")
        _make_step(db, flow_a, step_type="confirm", order=2)
        target = _make_flow(db, db.get(Popups, flow_a.popup_id))
        _make_step(db, target, step_type="confirm", order=0, title="Old confirm")

        locked: list[tuple[uuid.UUID, list[str]]] = []

        def spy(session: Session, flow_id: uuid.UUID) -> list[TicketingSteps]:
            steps = lock_flow_steps(session, flow_id)
            _assert_flow_locked(test_engine, flow_id)
            locked.append((flow_id, [s.title for s in steps]))
            return steps

        monkeypatch.setattr(crud_module, "lock_flow_steps", spy)

        copied = ticketing_steps_crud.copy_steps_to_flow(
            db,
            tenant_id=flow_a.tenant_id,
            popup_id=flow_a.popup_id,
            target_flow_id=target.id,
            source_flow_id=flow_a.id,
        )

        # Locked once, on the target, while its old steps were still there.
        assert locked == [(target.id, ["Old confirm"])]
        assert copied == 3
        assert _order(db, target) == ["tickets", "faqs", "confirm"]
        assert _order(db, flow_a) == ["tickets", "faqs", "confirm"]
