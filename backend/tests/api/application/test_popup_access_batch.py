"""``resolve_popups_access`` (many popups) agrees with ``resolve_popup_access``
(one popup) on every rung of the access ladder."""

import uuid

from sqlmodel import Session

from app.api.application.crud import applications_crud
from tests.api.popup._portal_list_seed import LADDER, seed_portal_tenant


def test_batch_and_single_agree_on_every_rung(db: Session) -> None:
    seeded = seed_portal_tenant(db, 2 * len(LADDER) + 2, translations=False)
    popup_ids = [
        *seeded.open_ids,
        *seeded.ended_rungs,
        *seeded.hidden_ids,
        uuid.uuid4(),  # no such popup
    ]
    stranger = uuid.uuid4()

    for human_id in (seeded.human.id, seeded.other_human.id, stranger):
        batch = applications_crud.resolve_popups_access(db, human_id, popup_ids)
        assert list(batch) == popup_ids
        for popup_id in popup_ids:
            single = applications_crud.resolve_popup_access(db, human_id, popup_id)
            assert batch[popup_id] == single, (human_id, popup_id)

    # The ladder itself, rung by rung, for the human it was seeded for.
    batch = applications_crud.resolve_popups_access(
        db, seeded.human.id, list(seeded.ended_rungs)
    )
    expected = {
        "accepted": ("application", "accepted", None),
        "accepted_and_rejected": ("application", "accepted", None),
        "in_review_with_ticket": ("attendee", None, None),
        "rejected_with_ticket": ("attendee", None, None),
        "ticket_only": ("attendee", None, None),
        "in_review": (None, "in review", "application_pending"),
        "rejected_then_in_review": (None, "in review", "application_pending"),
        "submitted": (None, "submitted", "application_pending"),
        "rejected": (None, "rejected", "application_rejected"),
        "draft_application": (None, None, "no_access"),
        "revoked_ticket": (None, None, "no_access"),
        "non_ticket_product": (None, None, "no_access"),
        "someone_elses_ticket": (None, None, "no_access"),
        "none": (None, None, "no_access"),
    }
    assert set(expected) == set(LADDER)
    for popup_id, rung in seeded.ended_rungs.items():
        access = batch[popup_id]
        assert access.allowed is LADDER[rung], rung
        assert (access.source, access.application_status, access.reason) == (
            expected[rung]
        ), rung


def test_empty_batch(db: Session) -> None:
    assert applications_crud.resolve_popups_access(db, uuid.uuid4(), []) == {}
