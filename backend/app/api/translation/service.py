import uuid
from typing import Any

from sqlmodel import Session, and_, col, or_, select

from app.api.translation.models import Translations

TRANSLATABLE_FIELDS: dict[str, list[str]] = {
    "popup": ["name", "tagline", "location"],
    "product": ["name", "description", "info_note"],
    "group": ["name", "description", "welcome_message"],
    "form_field": ["label", "placeholder", "help_text", "options"],
    "form_section": ["label", "description"],
    "ticketing_step": ["title", "description", "watermark"],
}


def parse_accept_language(accept_language: str | None) -> str | None:
    """Extract the primary language subtag from an Accept-Language header.

    Returns the base subtag ("es-AR" -> "es") of the first listed language,
    or None when the header is absent or empty. This is default-agnostic on
    purpose: it never special-cases English. When the requested language
    matches the entity's default, the overlay lookup simply finds no rows and
    the untranslated source is returned.
    """
    if not accept_language:
        return None
    lang = accept_language.split(",")[0].split("-")[0].strip()
    return lang or None


def get_translations_for_entity(
    session: Session,
    entity_type: str,
    entity_id: uuid.UUID,
    language: str,
) -> dict | None:
    """Fetch translation data for a single entity+language."""
    statement = select(Translations).where(
        Translations.entity_type == entity_type,
        Translations.entity_id == entity_id,
        Translations.language == language,
    )
    translation = session.exec(statement).first()
    return translation.data if translation else None


def get_translations_bulk(
    session: Session,
    entity_type: str,
    entity_ids: list[uuid.UUID],
    language: str,
) -> dict[uuid.UUID, dict]:
    """Fetch translations for multiple entities of the same type."""
    if not entity_ids:
        return {}

    statement = select(Translations).where(
        Translations.entity_type == entity_type,
        Translations.entity_id.in_(entity_ids),  # type: ignore[union-attr]
        Translations.language == language,
    )
    results = session.exec(statement).all()
    return {t.entity_id: t.data for t in results}


def get_translations_by_type(
    session: Session,
    entity_ids_by_type: dict[str, list[uuid.UUID]],
    language: str,
) -> dict[str, dict[uuid.UUID, dict]]:
    """``get_translations_bulk`` for several entity types in one query.

    Returns ``{entity_type: {entity_id: data}}`` with a (possibly empty)
    entry for every type asked about.
    """
    result: dict[str, dict[uuid.UUID, dict]] = {t: {} for t in entity_ids_by_type}
    clauses = [
        and_(
            Translations.entity_type == entity_type,
            col(Translations.entity_id).in_(ids),
        )
        for entity_type, ids in entity_ids_by_type.items()
        if ids
    ]
    if not clauses:
        return result
    statement = select(Translations).where(
        Translations.language == language, or_(*clauses)
    )
    for translation in session.exec(statement).all():
        result[translation.entity_type][translation.entity_id] = translation.data
    return result


def apply_translation_overlay(
    data: dict,
    translation: dict | None,
    translatable_fields: list[str],
) -> dict:
    """Overlay translated fields onto entity data."""
    if not translation:
        return data
    result = dict(data)
    for field in translatable_fields:
        if field in translation:
            result[field] = translation[field]
    return result


def deep_merge_translation(source: Any, overlay: Any) -> Any:
    """Recursively overlay translated text over a source structure.

    Used for nested config such as a ticketing step's ``template_config``: the
    translation stores a partial mirror holding only the translated text
    leaves, and everything it omits (ids, prices, flags, icons) is preserved
    from the source. Dicts merge key-wise, lists merge element-wise by index,
    and a non-empty string leaf in the overlay replaces the source value.
    """
    if isinstance(source, dict) and isinstance(overlay, dict):
        merged = dict(source)
        for key, ov in overlay.items():
            merged[key] = deep_merge_translation(source.get(key), ov)
        return merged
    if isinstance(source, list) and isinstance(overlay, list):
        merged = list(source)
        for index, ov in enumerate(overlay):
            if index < len(merged):
                merged[index] = deep_merge_translation(merged[index], ov)
            else:
                merged.append(ov)
        return merged
    if isinstance(overlay, str):
        return overlay if overlay.strip() else source
    return source


# Nested template_config keys whose value is user-visible copy. Kept in sync
# with the backoffice extractor (components/translations/templateConfigLeaves.ts).
_TEXT_LEAF_KEYS = frozenset(
    {
        "label",
        "description",
        "title",
        "subtitle",
        "card_title",
        "card_subtitle",
        "toggle_label",
        "footer_text",
        "question",
        "answer",
        "caption",
        "html",
        # Hero copy. `cta_label` is the button a visitor actually clicks and
        # `headline` is the largest text on the page, so leaving them out made
        # a "translated" checkout still open in the source language.
        "headline",
        "edition",
        "date_badge",
        "cta_label",
        "cta_hint",
    }
)
_TEXT_LIST_KEYS = frozenset({"benefits", "bullets"})


def extract_translatable_leaves(config: Any, prefix: str = "") -> dict[str, str]:
    """Flatten a nested template_config into path -> source text.

    Mirrors the backoffice leaf extractor: only known text keys are collected,
    keyed by a dot/index path ("sections.0.label", "insurance.benefits.2"), so
    the AI translator receives every visible string and nothing structural.
    """
    leaves: dict[str, str] = {}
    if isinstance(config, list):
        items: Any = enumerate(config)
    elif isinstance(config, dict):
        items = config.items()
    else:
        return leaves

    for key, value in items:
        path = f"{prefix}.{key}" if prefix else str(key)
        if key in _TEXT_LEAF_KEYS and isinstance(value, str):
            if value.strip():
                leaves[path] = value
        elif key in _TEXT_LIST_KEYS and isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, str) and item.strip():
                    leaves[f"{path}.{index}"] = item
        elif isinstance(value, (dict, list)):
            leaves.update(extract_translatable_leaves(value, path))
    return leaves


def apply_ticketing_step_overlay(data: dict, translation: dict | None) -> dict:
    """Overlay a ticketing step's translated flat fields and nested config.

    Title/description use the flat overlay; ``template_config`` is deep-merged
    so translated labels replace their source text while non-text config is
    preserved. A no-op when ``translation`` is None.
    """
    if not translation:
        return data
    result = apply_translation_overlay(
        data, translation, TRANSLATABLE_FIELDS["ticketing_step"]
    )
    config_overlay = translation.get("template_config")
    source_config = result.get("template_config")
    if isinstance(config_overlay, dict) and isinstance(source_config, dict):
        result = dict(result)
        result["template_config"] = deep_merge_translation(
            source_config, config_overlay
        )
    return result


def delete_translations_for_entity(
    session: Session,
    entity_type: str,
    entity_id: uuid.UUID,
) -> int:
    """Delete all translations for an entity. Returns count deleted."""
    statement = select(Translations).where(
        Translations.entity_type == entity_type,
        Translations.entity_id == entity_id,
    )
    translations = list(session.exec(statement).all())
    count = len(translations)
    for t in translations:
        session.delete(t)
    return count
