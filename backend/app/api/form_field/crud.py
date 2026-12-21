import re
import unicodedata
import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import or_
from sqlmodel import Session, col, func, select

from app.api.form_field.models import FormFields
from app.api.form_field.schemas import FormFieldCreate, FormFieldType, FormFieldUpdate
from app.api.form_section.models import FormSections
from app.api.popup.models import Popups
from app.api.shared.crud import BaseCRUD

if TYPE_CHECKING:
    from app.api.base_field_config.models import BaseFieldConfigs
    from app.api.sales_flow.models import SalesFlows
    from app.api.sales_flow.schemas import EffectiveFlowConfig


def _slugify(text: str) -> str:
    """Convert text to a slug suitable for use as a field name."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^\w\s]", "", text.lower())
    text = re.sub(r"[\s]+", "_", text).strip("_")
    return text[:80] or "field"


# Mirrors the portal `CHECKOUT_BASE_FIELD_KEYS` set in
# portal/src/app/checkout/types.ts. The /groups Express Checkout renders only
# base fields in this set OR whose target is "human", plus custom fields that
# share a section with those base fields. Required validation must use the
# same subset so backend doesn't reject what the form never asked for.
EXPRESS_CHECKOUT_BASE_FIELD_NAMES = frozenset(
    {
        "email",
        "first_name",
        "last_name",
        "telegram",
        "gender",
        "age",
        "residence",
    }
)


def _is_express_checkout_base_field(
    field_name: str, definition: dict[str, Any]
) -> bool:
    if field_name in EXPRESS_CHECKOUT_BASE_FIELD_NAMES:
        return True
    return definition.get("target") == "human"


_EXPRESS_UNSECTIONED_KEY = "__express_unsectioned__"


def _section_key(section_id: uuid.UUID | None) -> str:
    return str(section_id) if section_id else _EXPRESS_UNSECTIONED_KEY


class FormFieldsCRUD(BaseCRUD[FormFields, FormFieldCreate, FormFieldUpdate]):
    def __init__(self) -> None:
        super().__init__(FormFields)

    def get_by_name(
        self, session: Session, name: str, popup_id: uuid.UUID
    ) -> FormFields | None:
        statement = select(FormFields).where(
            FormFields.name == name, FormFields.popup_id == popup_id
        )
        return session.exec(statement).first()

    def generate_field_name(
        self,
        session: Session,
        label: str,
        popup_id: uuid.UUID,
        exclude_id: uuid.UUID | None = None,
    ) -> str:
        """Generate a unique field name from a label.

        ``exclude_id`` skips a field's own row in the collision check so a
        rename can't be suffixed against itself.
        """
        base = _slugify(label)
        name = base
        counter = 1
        while True:
            existing = self.get_by_name(session, name, popup_id)
            if existing is None or existing.id == exclude_id:
                return name
            name = f"{base}_{counter}"
            counter += 1

    def is_field_name_in_use(
        self, session: Session, name: str, popup_id: uuid.UUID
    ) -> bool:
        """Return True if submitted data or config references this field name.

        Checks application custom_fields (and their snapshots) plus ticketing
        step section visibility conditions. Once any of these reference the
        name, renaming it would orphan data, so the key must stay frozen.
        """
        from app.api.application.models import Applications, ApplicationSnapshots
        from app.api.ticketing_step.crud import ticketing_steps_crud

        app_stmt = (
            select(Applications.id)
            .where(
                Applications.popup_id == popup_id,
                col(Applications.custom_fields).has_key(name),
            )
            .limit(1)
        )
        if session.exec(app_stmt).first() is not None:
            return True

        snapshot_stmt = (
            select(ApplicationSnapshots.id)
            .join(
                Applications,
                col(ApplicationSnapshots.application_id) == col(Applications.id),
            )
            .where(
                Applications.popup_id == popup_id,
                col(ApplicationSnapshots.custom_fields).has_key(name),
            )
            .limit(1)
        )
        if session.exec(snapshot_stmt).first() is not None:
            return True

        steps, _ = ticketing_steps_crud.find_by_popup(session, popup_id, limit=1000)
        for step in steps:
            sections = (step.template_config or {}).get("sections", [])
            for section in sections:
                if not isinstance(section, dict):
                    continue
                visible_if = section.get("visible_if")
                if isinstance(visible_if, dict) and visible_if.get("field_id") == name:
                    return True

        return False

    def find_by_popup(
        self,
        session: Session,
        popup_id: uuid.UUID,
        skip: int = 0,
        limit: int = 100,
        search: str | None = None,
    ) -> tuple[list[FormFields], int]:
        """Returns ALL fields for the popup regardless of `sales_flow_id`
        (admin/legacy management surface — untouched by sdd/sales-flows
        slice 6 — see `find_by_flow` for one flow's own fields)."""
        statement = (
            select(FormFields)
            .outerjoin(FormSections, FormFields.section_id == FormSections.id)
            .where(FormFields.popup_id == popup_id)
            .order_by(FormSections.order, FormFields.position)  # type: ignore[arg-type]
        )

        # Apply text search if provided
        if search:
            search_term = f"%{search}%"
            statement = statement.where(
                or_(
                    col(FormFields.label).ilike(search_term),
                    col(FormFields.name).ilike(search_term),
                    col(FormFields.field_type).ilike(search_term),
                )
            )

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        statement = statement.offset(skip).limit(limit)
        results = list(session.exec(statement).all())

        return results, total

    def find_by_flow(
        self,
        session: Session,
        flow_id: uuid.UUID,
        skip: int = 0,
        limit: int = 100,
        search: str | None = None,
    ) -> tuple[list[FormFields], int]:
        """The form fields of `flow_id` — the only way to read a flow's form
        (sdd/sales-flows-rediseno slice 3). Empty means the flow has no
        fields, never that it should borrow another flow's."""
        statement = self._flow_statement(flow_id)

        if search:
            search_term = f"%{search}%"
            statement = statement.where(
                or_(
                    col(FormFields.label).ilike(search_term),
                    col(FormFields.name).ilike(search_term),
                    col(FormFields.field_type).ilike(search_term),
                )
            )

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        statement = statement.offset(skip).limit(limit)
        results = list(session.exec(statement).all())

        return results, total

    def list_by_flow(
        self, session: Session, flow_id: uuid.UUID, limit: int = 1000
    ) -> list[FormFields]:
        """``find_by_flow``'s first page without counting the fields."""
        statement = self._flow_statement(flow_id).limit(limit)
        return list(session.exec(statement).all())

    @staticmethod
    def _flow_statement(flow_id: uuid.UUID):
        return (
            select(FormFields)
            .outerjoin(FormSections, FormFields.section_id == FormSections.id)
            .where(FormFields.sales_flow_id == flow_id)
            .order_by(FormSections.order, FormFields.position)  # type: ignore[arg-type]
        )

    def validate_base_fields(
        self,
        session: Session,
        popup_id: uuid.UUID,
        app_data: dict[str, Any],
        human: Any,
        is_express_checkout: bool = False,
        sales_flow_id: uuid.UUID | None = None,
    ) -> tuple[bool, list[str]]:
        """Validate required base fields are present.

        `sales_flow_id` names the form the applicant actually filled in, as
        in ``validate_custom_fields``. Base field configs belong to one flow,
        so validating against the popup required every flow's base fields at
        once: a field marked required in one flow blocked submissions in
        another flow that never showed it. With a flow, exactly the base
        fields ``build_schema_for_flow`` renders as required are enforced
        (the flow's own configs, minus hidden sections and fields the flow's
        configuration turns off). Omitted keeps the popup-wide behaviour for
        callers that have no flow (applications created before flows).

        For fields with target=human, a value already stored on the Human
        satisfies the requirement (so humans that filled the field in a prior
        application don't have to retype it).

        Elementals (first_name, last_name) are skipped here because Pydantic
        enforces them at the ApplicationCreate layer.

        When ``is_express_checkout`` is True, required checks are limited to
        the reduced subset rendered by the portal /groups Express Checkout
        (mirrors ``isCheckoutBaseField`` in portal/src/app/checkout/types.ts).
        """
        from app.api.base_field_config.constants import BASE_FIELD_DEFINITIONS
        from app.api.base_field_config.crud import (
            base_field_configs_crud,
            field_applies_to_flow,
        )
        from app.api.form_section.crud import form_sections_crud
        from app.api.sales_flow.resolver import config_for

        flow_config = None
        if sales_flow_id is not None:
            configs = base_field_configs_crud.find_by_flow(session, sales_flow_id)
            sections, _ = form_sections_crud.find_by_flow(
                session, sales_flow_id, limit=None
            )
            flow_config = config_for(
                session, sales_flow_id=sales_flow_id, popup_id=popup_id
            )
        else:
            configs = base_field_configs_crud.find_by_popup(session, popup_id)
            sections, _ = form_sections_crud.find_by_popup(
                session, popup_id, limit=None
            )
        hidden_section_ids = {s.id for s in sections if s.hidden}
        errors: list[str] = []

        for config in configs:
            if not config.required:
                continue
            definition = BASE_FIELD_DEFINITIONS.get(config.field_name)
            if not definition:
                continue
            # Mirrors the schema: a field the flow turned off is not shown.
            if flow_config is not None and not field_applies_to_flow(
                config.field_name, flow_config
            ):
                continue
            if not definition.get("removable", True):
                continue
            if config.section_id and config.section_id in hidden_section_ids:
                continue
            if is_express_checkout and not _is_express_checkout_base_field(
                config.field_name, definition
            ):
                continue

            field_name = config.field_name
            value = app_data.get(field_name)
            if (
                (value is None or value == "")
                and definition["target"] == "human"
                and human is not None
            ):
                value = getattr(human, field_name, None)

            if value is None or value == "":
                label = config.label or definition["label"]
                errors.append(f"Required field '{label}' is missing")

        return len(errors) == 0, errors

    def validate_custom_fields(
        self,
        session: Session,
        popup_id: uuid.UUID,
        custom_fields: dict[str, Any] | None,
        skip_required: bool = False,
        is_express_checkout: bool = False,
        sales_flow_id: uuid.UUID | None = None,
    ) -> tuple[bool, list[str]]:
        """Validate custom_fields against form field definitions.

        `sales_flow_id` names the form the applicant actually filled in. A
        form belongs to one flow (sdd/sales-flows-rediseno), so validating
        against the popup meant validating against EVERY flow's fields at
        once: someone applying through a partner door was told a question
        from the general door was missing, one they were never shown and had
        no way to answer. Omitted keeps the popup-wide behaviour for callers
        that have no flow.

        When ``skip_required`` is True, presence/emptiness checks on required
        fields are bypassed (used for draft saves), but type and constraint
        validation still runs on whatever values were provided.

        When ``is_express_checkout`` is True, required checks are limited to
        custom fields whose section also contains an Express Checkout base
        field (mirrors ``getCheckoutMiniFormSchema`` in the portal).

        Returns tuple of (is_valid, list_of_errors).
        """
        if custom_fields is None:
            custom_fields = {}

        # The fields of the form that was actually shown.
        if sales_flow_id is not None:
            fields, _ = self.find_by_flow(session, sales_flow_id, skip=0, limit=1000)
        else:
            fields, _ = self.find_by_popup(session, popup_id, skip=0, limit=1000)
        field_map = {f.name: f for f in fields}

        # Hidden sections aren't asked on the portal, so skip required-field
        # validation for fields belonging to them.
        from app.api.form_section.crud import form_sections_crud

        if sales_flow_id is not None:
            sections, _ = form_sections_crud.find_by_flow(
                session, sales_flow_id, limit=None
            )
        else:
            sections, _ = form_sections_crud.find_by_popup(
                session, popup_id, limit=None
            )
        hidden_section_ids = {s.id for s in sections if s.hidden}

        # When the request comes from the /groups Express Checkout, only
        # custom fields sharing a section with an Express Checkout base field
        # were rendered — restrict required validation to that subset.
        express_section_keys: set[str] = set()
        if is_express_checkout:
            express_section_keys = self.get_express_checkout_section_keys(
                session, popup_id
            )

        errors: list[str] = []

        # Check required fields
        if not skip_required:
            for field in fields:
                if field.section_id and field.section_id in hidden_section_ids:
                    continue
                if (
                    is_express_checkout
                    and _section_key(field.section_id) not in express_section_keys
                ):
                    continue
                if field.required and field.name not in custom_fields:
                    errors.append(f"Required field '{field.label}' is missing")

        # Validate provided values
        for field_name, value in custom_fields.items():
            if field_name not in field_map:
                # Unknown field - could be from an old schema, skip validation
                continue

            field = field_map[field_name]

            # Skip validation for None/empty values on non-required fields
            if value is None or value == "":
                if field.required and not skip_required:
                    errors.append(f"Required field '{field.label}' cannot be empty")
                continue

            # Type-specific validation
            field_type = field.field_type

            if field_type == FormFieldType.NUMBER.value:
                if not isinstance(value, int | float):
                    try:
                        float(value)
                    except (ValueError, TypeError):
                        errors.append(f"Field '{field.label}' must be a number")

            elif field_type == FormFieldType.BOOLEAN.value:
                if not isinstance(value, bool):
                    errors.append(f"Field '{field.label}' must be a boolean")

            elif field_type == FormFieldType.SELECT.value:
                if field.options and value not in field.options:
                    errors.append(
                        f"Field '{field.label}' must be one of: {', '.join(field.options)}"
                    )

            elif field_type == FormFieldType.SELECT_CARDS.value:
                if field.options and value not in field.options:
                    errors.append(
                        f"Field '{field.label}' must be one of: {', '.join(field.options)}"
                    )

            elif field_type == FormFieldType.MULTISELECT.value:
                if not isinstance(value, list):
                    errors.append(f"Field '{field.label}' must be a list")
                elif field.options:
                    invalid = [v for v in value if v not in field.options]
                    if invalid:
                        errors.append(
                            f"Field '{field.label}' contains invalid options: {', '.join(invalid)}"
                        )

            elif field_type == FormFieldType.RADIO.value:
                if field.options and value not in field.options:
                    errors.append(
                        f"Field '{field.label}' must be one of: {', '.join(field.options)}"
                    )

            elif field_type == FormFieldType.MULTISELECT_DETAILED.value:
                if not isinstance(value, list):
                    errors.append(f"Field '{field.label}' must be a list")
                else:
                    if field.options:
                        invalid = [v for v in value if v not in field.options]
                        if invalid:
                            errors.append(
                                f"Field '{field.label}' contains invalid options: {', '.join(invalid)}"
                            )
                    cfg = field.config or {}
                    min_sel = cfg.get("min_selections")
                    max_sel = cfg.get("max_selections")
                    if isinstance(min_sel, int) and len(value) < min_sel:
                        errors.append(
                            f"Field '{field.label}' requires at least {min_sel} selection(s)"
                        )
                    if isinstance(max_sel, int) and len(value) > max_sel:
                        errors.append(
                            f"Field '{field.label}' allows at most {max_sel} selection(s)"
                        )

            elif field_type == FormFieldType.EMAIL.value:
                if isinstance(value, str) and "@" not in value:
                    errors.append(f"Field '{field.label}' must be a valid email")

            elif field_type == FormFieldType.URL.value:
                if isinstance(value, str) and not (
                    value.startswith("http://") or value.startswith("https://")
                ):
                    errors.append(f"Field '{field.label}' must be a valid URL")

            elif field_type == FormFieldType.DATE.value:
                if isinstance(value, str) and value:
                    min_d = field.min_date
                    max_d = field.max_date
                    if min_d and value < min_d:
                        errors.append(
                            f"'{field.label}': date must be on or after {min_d}"
                        )
                    if max_d and value > max_d:
                        errors.append(
                            f"'{field.label}': date must be on or before {max_d}"
                        )

        return len(errors) == 0, errors

    def get_express_checkout_section_keys(
        self,
        session: Session,
        popup_id: uuid.UUID,
        sales_flow_id: uuid.UUID | None = None,
    ) -> set[str]:
        """Section keys the portal /groups Express Checkout mini-form renders.

        A section is rendered when it contains at least one Express Checkout
        base field (mirrors ``getCheckoutMiniFormSchema`` in the portal).
        """
        from app.api.base_field_config.constants import BASE_FIELD_DEFINITIONS
        from app.api.base_field_config.crud import base_field_configs_crud

        section_keys: set[str] = set()
        base_configs = (
            base_field_configs_crud.find_by_flow(session, sales_flow_id)
            if sales_flow_id is not None
            else base_field_configs_crud.find_by_popup(session, popup_id)
        )
        for config in base_configs:
            definition = BASE_FIELD_DEFINITIONS.get(config.field_name)
            if not definition:
                continue
            if _is_express_checkout_base_field(config.field_name, definition):
                section_keys.add(_section_key(config.section_id))
        return section_keys

    def get_portal_rendered_field_names(
        self,
        session: Session,
        popup_id: uuid.UUID,
        is_express_checkout: bool = False,
        sales_flow_id: uuid.UUID | None = None,
    ) -> set[str]:
        """Names of custom fields the portal form currently renders.

        Mirrors ``build_schema_for_flow`` visibility: fields in hidden
        sections are excluded. When ``is_express_checkout`` is True, the set
        is further restricted to the sections the Express Checkout mini-form
        renders. Stored answers outside this set (deleted, renamed, or hidden
        fields) are never part of a portal payload, so update paths must
        preserve them instead of treating their absence as a cleared value.

        With a flow, only that flow's form decides which omitted answers
        were cleared. A visible sibling field with the same name must not
        erase a hidden answer in this form. Omission retains legacy scope.
        """
        from app.api.form_section.crud import form_sections_crud

        if sales_flow_id is not None:
            fields, _ = self.find_by_flow(session, sales_flow_id, skip=0, limit=1000)
            sections, _ = form_sections_crud.find_by_flow(
                session, sales_flow_id, limit=None
            )
        else:
            fields, _ = self.find_by_popup(session, popup_id, skip=0, limit=1000)
            sections, _ = form_sections_crud.find_by_popup(
                session, popup_id, limit=None
            )
        hidden_section_ids = {s.id for s in sections if s.hidden}

        express_section_keys: set[str] | None = None
        if is_express_checkout:
            express_section_keys = self.get_express_checkout_section_keys(
                session, popup_id, sales_flow_id=sales_flow_id
            )

        names: set[str] = set()
        for field in fields:
            if field.section_id and field.section_id in hidden_section_ids:
                continue
            if (
                express_section_keys is not None
                and _section_key(field.section_id) not in express_section_keys
            ):
                continue
            names.add(field.name)
        return names

    def build_schema_for_flow(
        self,
        session: Session,
        popup_id: uuid.UUID,
        flow_id: uuid.UUID,
        *,
        fields: list[FormFields] | None = None,
        sections: list[FormSections] | None = None,
    ) -> dict[str, Any]:
        """Build a JSON Schema-like structure for a sales flow's form.

        Sections, base fields and custom fields all come from `flow_id`'s
        own rows (sdd/sales-flows-rediseno slice 3). Nothing is inherited,
        so a flow with no form produces an empty schema rather than
        another flow's.

        This returns a schema that includes:
        - Base fields: human profile + application-level fields (source of truth)
        - Custom form fields defined for the flow
        Each base field includes a `target` indicating where the data lives:
        - "human": stored on the Human entity
        - "application": stored on the Application entity

        ``fields`` and ``sections``, when given, are the flow's rows as
        ``list_by_flow`` returns them, already loaded by the caller.
        """
        if fields is None:
            fields = self.list_by_flow(session, flow_id)

        # Load popup for interpolating help_text
        popup = session.get(Popups, popup_id)

        # Load this flow's own sections.
        from app.api.base_field_config.crud import base_field_configs_crud
        from app.api.form_section.crud import form_sections_crud
        from app.api.sales_flow.resolver import config_for

        db_sections = (
            sections
            if sections is not None
            else form_sections_crud.list_by_flow(session, flow_id)
        )
        flow_config = (
            config_for(session, sales_flow_id=flow_id, popup_id=popup.id)
            if popup
            else None
        )
        db_configs = base_field_configs_crud.find_by_flow(session, flow_id)

        return _assemble_schema(popup, flow_config, fields, db_sections, db_configs)

    def build_schemas_for_flows(
        self,
        session: Session,
        popup_id: uuid.UUID,
        flows: list["SalesFlows"],
    ) -> dict[uuid.UUID, dict[str, Any]]:
        """``build_schema_for_flow`` for many flows of one popup at once.

        Reads each table once for all `flows` instead of once per flow, so
        a list screen can show every flow's form without an N+1. Ordering
        matches the single-flow readers (section order, then position).
        """
        from app.api.base_field_config.models import BaseFieldConfigs
        from app.api.sales_flow.resolver import build_effective_config

        flow_ids = [flow.id for flow in flows]
        if not flow_ids:
            return {}

        popup = session.get(Popups, popup_id)

        fields_by_flow: dict[uuid.UUID, list[FormFields]] = {i: [] for i in flow_ids}
        for field in session.exec(
            select(FormFields)
            .outerjoin(FormSections, FormFields.section_id == FormSections.id)
            .where(col(FormFields.sales_flow_id).in_(flow_ids))
            .order_by(FormSections.order, FormFields.position)  # type: ignore[arg-type]
        ).all():
            fields_by_flow[field.sales_flow_id].append(field)

        sections_by_flow: dict[uuid.UUID, list[FormSections]] = {
            i: [] for i in flow_ids
        }
        for section in session.exec(
            select(FormSections)
            .where(col(FormSections.sales_flow_id).in_(flow_ids))
            .order_by(FormSections.order)  # type: ignore[arg-type]
        ).all():
            sections_by_flow[section.sales_flow_id].append(section)

        configs_by_flow: dict[uuid.UUID, list[BaseFieldConfigs]] = {
            i: [] for i in flow_ids
        }
        for config in session.exec(
            select(BaseFieldConfigs)
            .outerjoin(
                FormSections,
                BaseFieldConfigs.section_id == FormSections.id,  # type: ignore[arg-type]
            )
            .where(col(BaseFieldConfigs.sales_flow_id).in_(flow_ids))
            .order_by(FormSections.order, BaseFieldConfigs.position)  # type: ignore[arg-type]
        ).all():
            configs_by_flow[config.sales_flow_id].append(config)

        return {
            flow.id: _assemble_schema(
                popup,
                build_effective_config(flow, popup) if popup else None,
                fields_by_flow[flow.id],
                sections_by_flow[flow.id],
                configs_by_flow[flow.id],
            )
            for flow in flows
        }

    def copy_form_to_flow(
        self,
        session: Session,
        *,
        popup_id: uuid.UUID,
        tenant_id: uuid.UUID,
        target_flow_id: uuid.UUID,
        source_flow_id: uuid.UUID,
    ) -> dict[str, int]:
        """Copy a form (sections + base field configs + custom fields) from
                a source into `target_flow_id` as independent rows.

        This is how a flow gets a form without inheriting one
                (sdd/sales-flows-rediseno R3): copying is an explicit one-time
                event, after which the two flows are independent and editing either
                never affects the other. `source_flow_id` names the flow to copy
                from and copies exactly its own rows — copying an empty flow yields
                an empty target, which is the honest answer. HTTP endpoint:
                POST /form-fields/copy-to-flow/{target_flow_id}; the backoffice
                surfaces it as a confirm dialog on the flow detail page.

                The target's existing flow-tier rows are deleted first (same
                transaction), so this genuinely REPLACES rather than appends —
                matching the confirm dialog's promise.

                Returns a count of copied rows per table for caller/test assertions.
        """
        from app.api.base_field_config.crud import base_field_configs_crud
        from app.api.base_field_config.models import BaseFieldConfigs
        from app.api.form_section.crud import form_sections_crud

        source_sections, _ = form_sections_crud.find_by_flow(
            session, source_flow_id, limit=None
        )
        source_configs = base_field_configs_crud.find_by_flow(session, source_flow_id)
        source_fields, _ = self.find_by_flow(session, source_flow_id, limit=1000)

        # Clear the target's existing own rows first (replace, not append).
        # FK-safe order: fields/configs reference section_id, so delete
        # them before their sections.
        existing_fields, _ = self.find_by_flow(session, target_flow_id, limit=1000)
        existing_configs = base_field_configs_crud.find_by_flow(session, target_flow_id)
        existing_sections, _ = form_sections_crud.find_by_flow(
            session, target_flow_id, limit=None
        )
        # The database guard prevents deleting protected sections directly.
        # A confirmed replacement can remove them by clearing the marker
        # first, within this same transaction; the copied source keeps its
        # own protection markers below.
        for section in existing_sections:
            if section.protected:
                section.protected = False
                session.add(section)
        session.flush()
        for row in (*existing_fields, *existing_configs, *existing_sections):
            session.delete(row)
        session.flush()

        section_id_map: dict[uuid.UUID, uuid.UUID] = {}
        for section in source_sections:
            new_section = FormSections(
                tenant_id=tenant_id,
                popup_id=popup_id,
                sales_flow_id=target_flow_id,
                label=section.label,
                description=section.description,
                order=section.order,
                protected=section.protected,
                hidden=section.hidden,
                kind=section.kind,
            )
            session.add(new_section)
            session.flush()
            section_id_map[section.id] = new_section.id

        for config in source_configs:
            session.add(
                BaseFieldConfigs(
                    tenant_id=tenant_id,
                    popup_id=popup_id,
                    sales_flow_id=target_flow_id,
                    field_name=config.field_name,
                    section_id=section_id_map.get(config.section_id)
                    if config.section_id
                    else None,
                    position=config.position,
                    required=config.required,
                    label=config.label,
                    placeholder=config.placeholder,
                    help_text=config.help_text,
                    options=config.options,
                    field_type=config.field_type,
                )
            )

        for field in source_fields:
            session.add(
                FormFields(
                    tenant_id=tenant_id,
                    popup_id=popup_id,
                    sales_flow_id=target_flow_id,
                    name=field.name,
                    label=field.label,
                    short_label=field.short_label,
                    field_type=field.field_type,
                    section_id=section_id_map.get(field.section_id)
                    if field.section_id
                    else None,
                    position=field.position,
                    required=field.required,
                    options=field.options,
                    placeholder=field.placeholder,
                    help_text=field.help_text,
                    min_date=field.min_date,
                    max_date=field.max_date,
                    config=dict(field.config) if field.config else None,
                    width=field.width,
                )
            )

        session.commit()

        return {
            "sections": len(source_sections),
            "base_fields": len(source_configs),
            "fields": len(source_fields),
        }


form_fields_crud = FormFieldsCRUD()


def _assemble_schema(
    popup: Popups | None,
    flow_config: "EffectiveFlowConfig | None",
    fields: list[FormFields],
    db_sections: list[FormSections],
    db_configs: list["BaseFieldConfigs"],
) -> dict[str, Any]:
    """Turn one flow's already loaded form rows into its schema.

    No database access: shared by ``build_schema_for_flow`` and
    ``build_schemas_for_flows`` so the single and batched readers cannot
    drift apart.
    """
    popup_name = popup.name if popup else "the event"

    # Hidden sections are dropped from the schema entirely (and so are
    # their fields). The data + section row stay in the DB so the admin
    # can switch them back on without losing configuration.
    hidden_section_ids = {s.id for s in db_sections if s.hidden}
    visible_sections = [s for s in db_sections if not s.hidden]

    # Base fields are driven 100% by BaseFieldConfigs rows: if a config
    # exists for this popup, the field is asked. The catalog is only
    # consulted for non-configurable code-level properties (type, target).
    from app.api.base_field_config.constants import BASE_FIELD_DEFINITIONS
    from app.api.base_field_config.crud import field_applies_to_flow

    base_fields: dict[str, Any] = {}
    for config in db_configs:
        definition = BASE_FIELD_DEFINITIONS.get(config.field_name)
        if not definition:
            # Config references a field no longer in the catalog.
            continue
        # Gate by current popup flags: configs persist when an admin turns
        # a flag off, but we stop surfacing them until it's re-enabled.
        # Sections left empty by this filter are skipped by the portal
        # (it drops sections with no base/custom fields).
        if flow_config and not field_applies_to_flow(config.field_name, flow_config):
            continue
        if config.section_id and config.section_id in hidden_section_ids:
            continue
        entry: dict[str, Any] = {
            "type": config.field_type or definition["type"],
            "target": definition["target"],
            "label": config.label or "",
            "required": config.required,
            "section_id": str(config.section_id) if config.section_id else None,
            "position": config.position,
        }
        if config.options:
            entry["options"] = config.options
        if config.placeholder:
            entry["placeholder"] = config.placeholder
        if config.help_text:
            entry["help_text"] = config.help_text.replace("{popup_name}", popup_name)
        base_fields[config.field_name] = entry

    # Build custom fields schema
    custom_fields = {}
    for field in fields:
        if field.section_id and field.section_id in hidden_section_ids:
            continue
        custom_entry: dict[str, Any] = {
            "type": field.field_type,
            "label": field.label,
            "required": field.required,
            "section_id": str(field.section_id) if field.section_id else None,
            "position": field.position,
            "min_date": field.min_date,
            "max_date": field.max_date,
        }
        if field.short_label:
            custom_entry["short_label"] = field.short_label
        if field.options:
            custom_entry["options"] = field.options
        if field.placeholder:
            custom_entry["placeholder"] = field.placeholder
        if field.help_text:
            custom_entry["help_text"] = field.help_text
        if field.config:
            custom_entry["config"] = field.config
        if field.width:
            custom_entry["width"] = field.width
        custom_fields[field.name] = custom_entry

    # Build sections list from DB (visible only — hidden sections are
    # not surfaced to the consumer).
    sections = [
        {
            "id": str(s.id),
            "label": s.label,
            "description": s.description,
            "order": s.order,
            "kind": s.kind,
        }
        for s in visible_sections
    ]

    return {
        "base_fields": base_fields,
        "custom_fields": custom_fields,
        "sections": sections,
    }
