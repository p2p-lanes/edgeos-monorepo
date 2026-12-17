import uuid

from sqlmodel import Session, func, select

from app.api.form_section.models import FormSections
from app.api.form_section.schemas import FormSectionCreate, FormSectionUpdate
from app.api.shared.crud import BaseCRUD


class FormSectionsCRUD(BaseCRUD[FormSections, FormSectionCreate, FormSectionUpdate]):
    def __init__(self) -> None:
        super().__init__(FormSections)

    def find_by_popup(
        self,
        session: Session,
        popup_id: uuid.UUID,
        skip: int = 0,
        limit: int | None = 100,
    ) -> tuple[list[FormSections], int]:
        """Find sections for a popup ordered by position.

        limit=None returns all sections (no offset/limit) — callers that
        post-filter in Python need the full set to paginate correctly.

        Returns ALL sections for the popup regardless of `sales_flow_id`
        (admin/legacy management surface — untouched by sdd/sales-flows
        slice 6 — see `find_by_flow` for one flow's own sections).
        """
        statement = (
            select(FormSections)
            .where(FormSections.popup_id == popup_id)
            .order_by(FormSections.order)
        )

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        if limit is not None:
            statement = statement.offset(skip).limit(limit)
        results = list(session.exec(statement).all())

        return results, total

    def find_by_flow(
        self,
        session: Session,
        flow_id: uuid.UUID,
        skip: int = 0,
        limit: int | None = 100,
    ) -> tuple[list[FormSections], int]:
        """Sections owned exclusively by `flow_id` (sdd/sales-flows slice 6)."""
        statement = self._flow_statement(flow_id)

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        if limit is not None:
            statement = statement.offset(skip).limit(limit)
        results = list(session.exec(statement).all())

        return results, total

    def list_by_flow(self, session: Session, flow_id: uuid.UUID) -> list[FormSections]:
        """Every section of `flow_id`, in order, without counting them."""
        return list(session.exec(self._flow_statement(flow_id)).all())

    @staticmethod
    def _flow_statement(flow_id: uuid.UUID):
        return (
            select(FormSections)
            .where(FormSections.sales_flow_id == flow_id)
            .order_by(FormSections.order)  # type: ignore[arg-type]
        )


form_sections_crud = FormSectionsCRUD()
