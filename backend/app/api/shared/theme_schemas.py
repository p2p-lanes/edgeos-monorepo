"""Sparse theme layers, matching packages/shared-theme/src/{schema,merge}.ts."""

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    field_validator,
)

# Snapshot of THEME_PRESETS keyed by id, so the API can run without Node.
_PRESETS = json.loads(Path(__file__).with_name("theme_presets.json").read_text())

_NUMBER = r"[+-]?(?:[0-9]*\.)?[0-9]+"
_CHANNEL = rf"{_NUMBER}%?"
_HUE = rf"{_NUMBER}(?:deg|grad|rad|turn)?"
_HEX = r"#[a-f0-9]{3}(?:[a-f0-9]{3}(?:[a-f0-9]{2})?)?"


def _channels(first: str, second: str, third: str) -> str:
    modern = rf"{first} +{second} +{third}(?: */ *{_CHANNEL})?"
    legacy = rf"{first} *, *{second} *, *{third}(?: *, *{_CHANNEL})?"
    return rf"\( *(?:{modern}|{legacy}) *\)"


_RGB = "rgba?" + _channels(_CHANNEL, _CHANNEL, _CHANNEL)
_HSL = "hsla?" + _channels(_HUE, _CHANNEL, _CHANNEL)
_OKLCH = "oklch" + _channels(_CHANNEL, _CHANNEL, _HUE)
Color = Annotated[str, Field(pattern=rf"(?i)^(?:{_HEX}|{_RGB}|{_HSL}|{_OKLCH})$")]
Font = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ]{0,48}$")]
Length = Annotated[
    str, Field(pattern=r"^(?:[0-9]*\.)?[0-9]+(?:px|rem|em|%|pt|vw|vh)?$")
]
Percentage = Annotated[float, Field(ge=0, le=100)]
_Filter = Annotated[
    str,
    Field(
        pattern=rf"^(?:none|(?: *(?:brightness|contrast|grayscale|invert|opacity|saturate|sepia|hue-rotate)\({_HUE}%?\))+)$"
    ),
]


def _validate_url(value: str) -> str:
    # Keep signed URLs byte-for-byte intact. Only local development uses HTTP.
    if any(c.isspace() or not c.isprintable() or c in "\\\"'<>" for c in value):
        raise ValueError("Invalid characters in theme URL")
    # Check the original host before HttpUrl normalizes abbreviated IPv4
    # addresses and repairs malformed authorities.
    parts = urlsplit(value)
    if not parts.hostname or parts.username is not None:
        raise ValueError("Expected an absolute URL without credentials")
    if parts.scheme == "http" and not (
        parts.hostname in {"localhost", "127.0.0.1"}
        or parts.hostname.endswith(".localhost")
    ):
        raise ValueError("HTTP is only allowed for local development")
    HttpUrl(value)
    return value


ThemeUrl = Annotated[str, AfterValidator(_validate_url)]


class _Tokens(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class ThemeColors(_Tokens):
    model_config = ConfigDict(extra="allow")
    # Legacy and future color names, including primary.
    __pydantic_extra__: dict[str, Color | float | bool | None] = Field(init=False)

    mode: Literal["light", "dark"] | None = None
    primary_color: Color | None = None
    primary_foreground_color: Color | None = None
    secondary_color: Color | None = None
    accent_color: Color | None = None
    background_color: Color | None = None
    foreground_color: Color | None = None
    surface_color: Color | None = None
    surface_foreground_color: Color | None = None
    sidebar_background_color: Color | None = None
    sidebar_foreground_color: Color | None = None
    muted_color: Color | None = None
    muted_foreground_color: Color | None = None
    border_color: Color | None = None
    input_color: Color | None = None
    surface_tint_intensity: Percentage | None = None
    checkout_navbar_bg: Color | None = None
    checkout_subtitle_color: Color | None = None
    checkout_bottom_bar_bg_color: Color | None = None
    checkout_bottom_bar_text_color: Color | None = None
    checkout_watermark_color: Color | None = None
    checkout_nav_text_color: Color | None = None
    checkout_nav_monochrome_emoji: bool | _Filter | None = None
    card_background_color: Color | None = None
    card_foreground_color: Color | None = None


class ThemeTypography(_Tokens):
    font_base_size: Length | None = None
    font_heading_scale: Annotated[float, Field(ge=1, le=3)] | None = None
    font_family: Font | None = None
    font_heading_family: Font | None = None
    font_mono_family: Font | None = None
    heading_weight: Literal[500, 600, 700, 800] | None = None
    heading_tracking: Literal["tight", "normal", "wide"] | None = None
    uppercase_eyebrows: bool | None = None


class ThemeShape(_Tokens):
    radius: Length | None = None
    border_radius: Length | None = None
    card_style: Literal["flat", "bordered", "elevated", "glass", "brutalist"] | None = (
        None
    )
    button_style: Literal["solid", "soft", "outline", "gradient"] | None = None
    badge_style: Literal["pill", "rounded", "square", "outline"] | None = None
    density: Literal["compact", "comfortable", "airy"] | None = None


class SurfaceBackground(_Tokens):
    type: Literal["none", "solid", "gradient", "texture", "media"] | None = None
    color: Color | None = None
    gradient_preset: (
        Literal["aurora", "mesh_soft", "radial_glow", "diagonal", "sunset", "spotlight"]
        | None
    ) = None
    gradient_intensity: Percentage | None = None
    texture: (
        Literal[
            "grain",
            "dots",
            "grid",
            "topographic",
            "paper",
            "hatch",
            "geometric",
            "halftone",
        ]
        | None
    ) = None
    texture_opacity: Percentage | None = None
    texture_scale: Literal["sm", "md", "lg"] | None = None
    texture_tint: Color | None = None
    media_url: ThemeUrl | None = None
    media_type: Literal["image", "video"] | None = None
    focal_point: Annotated[str, Field(pattern=r"^[A-Za-z0-9 .%,-]+$")] | None = None
    overlay_color: Color | None = None
    overlay_opacity: Percentage | None = None
    overlay_vignette: bool | None = None
    blur_px: Annotated[float, Field(ge=0, le=24)] | None = None
    blend_mode: (
        Literal["normal", "multiply", "overlay", "soft-light", "luminosity"] | None
    ) = None


class ThemeBackgrounds(_Tokens):
    portal: SurfaceBackground | None = None
    login: SurfaceBackground | None = None
    hero: SurfaceBackground | None = None
    checkout: SurfaceBackground | None = None
    thank_you: SurfaceBackground | None = None


class ThemeLayout(_Tokens):
    portal_shell: (
        Literal["sidebar", "floating_sidebar", "top_nav", "icon_rail"] | None
    ) = None
    content_width: Literal["focused", "standard", "wide"] | None = None
    login_layout: Literal["split", "centered", "minimal"] | None = None
    hero_image_fit: Literal["cover", "contain", "hidden"] | None = None


class ThemeBranding(_Tokens):
    logo_light_url: ThemeUrl | None = None
    logo_dark_url: ThemeUrl | None = None
    favicon_url: ThemeUrl | None = None
    login_headline: str | None = None
    login_subtitle: str | None = None
    footer_text: str | None = None


class _LegacyBackground(_Tokens):
    color: Color | None = None
    image_url: ThemeUrl | None = None


class _LegacyIcon(_Tokens):
    show: bool | None = None
    color: Color | None = None


class _LegacyCTA(_Tokens):
    show: bool | None = None
    label: str | None = None
    url: ThemeUrl | None = None


class ThemeThankYou(_Tokens):
    model_config = ConfigDict(extra="allow")

    title: str | None = None
    description: str | None = None
    background_color: Color | None = None
    background_image_url: ThemeUrl | None = None
    text_color: Color | None = None
    accent_color: Color | None = None
    icon_name: str | None = None
    icon_url: ThemeUrl | None = None
    cta_label: str | None = None
    cta_url: ThemeUrl | None = None
    show_order_summary: bool | None = None
    background: _LegacyBackground | None = None
    icon: _LegacyIcon | None = None
    cta: _LegacyCTA | None = None


_MAX_CUSTOM_CSS_BYTES = 50_000
_CSS_FORBIDDEN = (
    (r"</style", "</style>"),
    (r"<script", "<script>"),
    (r"@import\b", "@import"),
    (r"expression\s*\(", "expression()"),
    (r"javascript\s*:", "javascript:"),
    (r"vbscript\s*:", "vbscript:"),
    (r"(?:^|[;{\s])behavior\s*:", "behavior:"),
    (r"(?:^|[;{\s])-moz-binding\s*:", "-moz-binding:"),
    # Attribute selectors on `value` can leak typed input through url() fetches,
    # whatever element or pseudo-class wraps them.
    (r"\[\s*value\s*[\^$*~|]?=", "[value] attribute selectors"),
    # image-set() accepts bare strings, which would skip the url() checks below.
    (r"image-set\s*\(", "image-set()"),
)
_CSS_ESCAPE = re.compile(r"\\(?:([a-fA-F0-9]{1,6})[ \t\r\n\f]?|(\r\n|[\r\n\f])|(.))")
_CSS_URL = re.compile(r"""(?:'([^']*)'|"([^"]*)"|([^'")]*+))\s*\)""")


def _decode_css_escape(match: re.Match[str]) -> str:
    hex_code, newline, char = match.groups()
    if hex_code:
        code = int(hex_code, 16)
        return chr(code) if 0 < code <= 0x10FFFF else "\ufffd"
    return "" if newline else char


def _validate_custom_css(css: str) -> str:
    if len(css.encode("utf-8")) > _MAX_CUSTOM_CSS_BYTES:
        raise ValueError("Custom CSS exceeds 50,000 UTF-8 bytes")

    # Inspect both literal markup and escaped CSS without rewriting saved styles.
    decoded = _CSS_ESCAPE.sub(_decode_css_escape, css)
    normalized = re.sub(r"/\*.*?(?:\*/|\Z)", "", decoded, flags=re.DOTALL)
    for pattern, label in _CSS_FORBIDDEN:
        if re.search(pattern, css, re.I) or re.search(pattern, normalized, re.I):
            raise ValueError(f"Custom CSS cannot contain {label}")

    # Comment delimiters inside quoted strings are literal URL characters.
    for start in re.finditer(r"url\(\s*", decoded, re.I):
        match = _CSS_URL.match(decoded, start.end())
        if not match:
            raise ValueError("Invalid custom CSS url()")
        url = next(group for group in match.groups() if group is not None).strip()
        if url.startswith("/") and not url.startswith("//") and "\\" not in url:
            continue
        try:
            _validate_url(url)
        except ValueError as exc:
            raise ValueError(
                "Custom CSS url() requires HTTPS, local development HTTP, "
                "or a root-relative path"
            ) from exc
    return css


class ThemeConfig(_Tokens):
    model_config = ConfigDict(extra="allow")

    schema_version: Annotated[int, Field(ge=1, le=2)] | None = None
    preset: (
        Literal[
            "clean_studio",
            "editorial_serif",
            "warm_organic",
            "midnight_neon",
            "brutalist_mono",
            "festival_botanical",
            "sunlit_mediterranean",
            "civic_minimal",
        ]
        | None
    ) = None
    colors: ThemeColors | None = None
    typography: ThemeTypography | None = None
    radius: Length | None = None
    border_radius: Length | None = None
    shape: ThemeShape | None = None
    backgrounds: ThemeBackgrounds | None = None
    layout: ThemeLayout | None = None
    branding: ThemeBranding | None = None
    checkout_shell: Literal["scrolly", "stepper"] | None = None
    checkout_skin: Literal["default", "amanita"] | None = None
    checkout_watermark_visible: bool | None = None
    checkout_background_contexts: (
        list[Literal["checkout", "groups", "passes"]] | None
    ) = None
    thank_you: ThemeThankYou | None = None
    custom_css: str | None = None
    custom_css_enabled: bool | None = None

    @field_validator("custom_css")
    @classmethod
    def validate_custom_css(cls, value: str | None) -> str | None:
        return _validate_custom_css(value) if value is not None else None


def validate_theme_config(data: dict | None) -> dict | None:
    if data is None:
        return None
    return ThemeConfig.model_validate(data).model_dump(exclude_unset=True)


ValidatedTheme = Annotated[dict | None, AfterValidator(validate_theme_config)]


def _merge(base: dict, override: dict) -> dict:
    result = base.copy()
    for key, value in override.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def merge_theme_configs(*layers: dict | None) -> dict:
    """Expand each preset before applying the layer, in increasing precedence."""
    result: dict = {}
    for layer in layers:
        if not layer:
            continue
        preset_id = layer.get("preset")
        preset = _PRESETS.get(preset_id) if isinstance(preset_id, str) else None
        # Apply explicit nulls last so they also clear inherited values.
        if preset:
            result = _merge(result, preset)
        result = _merge(result, layer)
    return result


class ThemeDraftUpdate(BaseModel):
    theme_config: ValidatedTheme


class ThemeStateResponse(BaseModel):
    published: dict | None
    draft: dict | None
    inherited: dict | None
    effective_published: dict | None
    effective_draft: dict | None
    has_unpublished_changes: bool
