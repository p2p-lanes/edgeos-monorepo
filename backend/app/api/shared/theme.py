"""Common lifecycle for tenant, popup and sales flow themes."""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from fastapi import HTTPException
from sqlmodel import Session

from app.api.shared.theme_schemas import ThemeStateResponse, merge_theme_configs


class ThemeOwner(Protocol):
    theme_config: dict | None
    theme_draft_config: dict | None


def published_tenant_theme(main_db: Session, tenant_id: UUID) -> dict | None:
    """The tenant role cannot read tenants. Use the tenant ID of the RLS-scoped row."""
    from app.api.tenant.models import Tenants

    tenant = main_db.get(Tenants, tenant_id)
    if tenant is None or tenant.deleted:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return tenant.theme_config


@dataclass
class ThemeEditor[Owner: ThemeOwner]:
    db: Session
    owner: Owner
    parents: tuple[dict | None, ...] = ()

    def _effective(self, layer: dict | None = None) -> dict | None:
        # Re-expanding a merged parent preset could restore suppressed tokens.
        return merge_theme_configs(*self.parents, layer) or None

    def state(self) -> ThemeStateResponse:
        published = self.owner.theme_config
        draft = self.owner.theme_draft_config
        inherited = self._effective()
        effective = self._effective(published) if published else inherited
        preview = effective
        if draft is not None:
            preview = self._effective(draft) if draft else inherited
        return ThemeStateResponse(
            published=published,
            draft=draft,
            inherited=inherited,
            effective_published=effective,
            effective_draft=preview,
            has_unpublished_changes=draft is not None,
        )

    def save_draft(self, config: dict | None) -> ThemeStateResponse:
        """Store a validated layer. An empty dict requests a reset, None discards it."""
        self.owner.theme_draft_config = config
        self.db.commit()
        return self.state()

    def publish(self) -> ThemeStateResponse:
        # Retrying publish after a successful commit must not wipe the theme.
        draft = self.owner.theme_draft_config
        if draft is None:
            return self.state()
        self.owner.theme_config = draft or None
        return self.save_draft(None)
