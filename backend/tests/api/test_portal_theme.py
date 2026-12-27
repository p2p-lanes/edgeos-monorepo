"""Theme validation, publication boundaries and effective checkout appearance."""

import asyncio
import uuid
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlmodel import Session

from app.api.popup.models import Popups
from app.api.popup.schemas import PopupCreate, PopupUpdate
from app.api.sales_flow.schemas import (
    SalesFlowCreate,
    SalesFlowUpdate,
    parse_portal_theme_config,
)
from app.api.shared.enums import UserRole
from app.api.shared.theme_schemas import (
    _PRESETS,
    ThemeDraftUpdate,
    merge_theme_configs,
    validate_theme_config,
)
from app.api.tenant.crud import tenants_crud
from app.api.tenant.models import Tenants
from app.api.tenant.schemas import TenantCreate, TenantUpdate
from app.api.user.models import Users
from app.core.config import settings
from app.core.redis import domain_cache
from app.core.security import create_access_token
from app.services import image_ingestion
from tests._flow_helpers import default_flow_id, seed_default_steps


@pytest.mark.parametrize("style", ["pill", "rounded", "square", "outline"])
def test_badge_style_round_trip(style):
    layer = {"shape": {"badge_style": style}}
    assert validate_theme_config(layer) == layer


def test_checkout_watermark_override():
    layer = {"checkout_watermark_visible": False}
    saved = validate_theme_config(layer)
    assert saved == layer
    merged = merge_theme_configs(
        {"checkout_watermark_visible": True}, saved, {"preset": "brutalist_mono"}
    )
    assert merged is not None
    assert merged["checkout_watermark_visible"] is False
    assert merged["shape"]["badge_style"] == "square"


@pytest.mark.parametrize("fit", ["cover", "contain", "hidden"])
def test_hero_image_fit_round_trip_and_inheritance(fit):
    layer = {"layout": {"hero_image_fit": fit}}
    assert validate_theme_config(layer) == layer
    merged = merge_theme_configs(layer, {"layout": {"content_width": "wide"}})
    assert merged is not None
    assert merged["layout"] == {"hero_image_fit": fit, "content_width": "wide"}
    cleared = merge_theme_configs(layer, {"layout": {"hero_image_fit": None}})
    assert "hero_image_fit" not in (cleared or {}).get("layout", {})


def test_invalid_hero_image_fit():
    with pytest.raises(ValidationError):
        validate_theme_config({"layout": {"hero_image_fit": "stretch"}})


def test_sparse_v1_and_v2_round_trip():
    v1 = {
        "colors": {
            "primary": "#ABC",
            "checkout_nav_monochrome_emoji": "brightness(0) invert(1)",
        },
        "typography": {"font_base_size": "18px", "font_family": "DM Sans"},
        "radius": ".5rem",
        "border_radius": "0",
        "checkout_shell": "stepper",
        "checkout_skin": "amanita",
        "checkout_background_contexts": ["groups", "passes"],
        "thank_you": {
            "background": {"color": "#11223344", "image_url": "https://cdn.example/bg"},
            "icon": {"show": False, "color": "rgb(10, 20, 30)"},
            "cta": {"show": True, "url": "https://example.org", "label": "Visit"},
            "custom_copy": "See you soon",
        },
    }
    v2 = {
        "schema_version": 2,
        "preset": "editorial_serif",
        "colors": {
            "primary_color": "oklch(70% 0.15 23 / 90%)",
            "surface_tint_intensity": 0,
            "accent_color": None,
        },
        "typography": {
            "font_heading_scale": 3,
            "heading_weight": 500,
            "font_mono_family": "Source Code Pro",
        },
        "shape": {"card_style": "glass", "density": "airy"},
        "layout": {"portal_shell": "icon_rail"},
        "backgrounds": {
            "login": {
                "type": "media",
                "media_url": "http://localhost:9000/test.png",
                "blur_px": 24,
                "overlay_color": "rgba(0,0,0,0.5)",
                "overlay_opacity": 100,
            },
            "portal": {
                "color": "hsl(60 10% 30%)",
                "texture_tint": "hsla(60, 10%, 30%, .2)",
            },
            "hero": None,
        },
        "branding": {"favicon_url": "http://127.0.0.1:9000/icon.png"},
    }
    assert validate_theme_config(None) is None
    for layer in (v1, v2, {}):
        assert validate_theme_config(layer) == layer
    assert parse_portal_theme_config(
        {"colors": {"accent_color": None}, "radius": None}
    ) == {"colors": {}}


@pytest.mark.parametrize(
    "bad",
    [
        {"colors": {"primary_color": value}}
        for value in [
            "#abcd",
            "#abc;display:none",
            "rgb(1,2,3){}",
            "url(https://example.org)",
            "rgb(expression(1))",
            "var(--foo)",
        ]
    ]
    + [
        {"shape": {"badge_style": "invalid"}},
        {"colors": {"input_color": "url(x)"}},
        {"colors": {"checkout_nav_monochrome_emoji": "url(x)"}},
        {"typography": {"font_heading_family": "Inter; color:red"}},
        {"typography": {"font_family": "x" * 50}},
        {"typography": {"font_heading_scale": 0.9}},
        {"typography": {"font_heading_scale": 3.1}},
        {"colors": {"surface_tint_intensity": 101}},
        {"branding": {"logo_light_url": "javascript:alert(1)"}},
        {"branding": {"logo_dark_url": "http://localhost.example.org/logo"}},
        {"branding": {"favicon_url": "http://localhost@example.org/image"}},
        {"backgrounds": {"checkout": {"media_url": "data:image/png;base64,abcd"}}},
        {"thank_you": {"cta": {"url": "javascript:alert(1)"}}},
        {"thank_you": {"background": {"color": "red;position:absolute"}}},
        {"thank_you": {"icon_url": "http://example.org/"}},
        {"shape": {"radius": "1rem;display:none"}},
        {"preset": "bogus"},
        {"schema_version": True},
        {"branding": {"favicon_url": "http://127.1/image"}},
        {"branding": {"favicon_url": "https:///example.org/image"}},
    ]
    + [
        {"backgrounds": {"portal": {name: value}}}
        for name, value in [
            ("gradient_intensity", -1),
            ("texture_opacity", 101),
            ("overlay_opacity", -1),
            ("blur_px", 25),
        ]
    ],
)
def test_invalid_theme(bad):
    with pytest.raises(ValidationError):
        validate_theme_config(bad)


_CUSTOM_CSS = """
@keyframes rise { from { transform: translateY(4px) } }
@media (min-width: 40rem) {
  @supports (backdrop-filter: blur(8px)) {
    [data-edgeos-part="card"] {
      --accent: #123;
      background: linear-gradient(var(--accent), transparent), url('/card.png');
      backdrop-filter: blur(8px);
      clip-path: inset(2px);
      animation: rise 1s;
      scroll-behavior: smooth;
    }
  }
}
"""


def test_custom_css_layers():
    base = {"custom_css": _CUSTOM_CSS, "custom_css_enabled": True}
    assert validate_theme_config(base) == base
    disabled = {"custom_css_enabled": False}
    assert merge_theme_configs(base, disabled) == {**base, **disabled}
    override = {"custom_css": "body { color: red }"}
    assert merge_theme_configs(base, disabled, override) == {**override, **disabled}
    clear = validate_theme_config({"custom_css": None, "custom_css_enabled": None})
    assert merge_theme_configs(base, clear) == {}
    preset = {"preset": "clean_studio"}
    assert merge_theme_configs(base, preset | clear) == merge_theme_configs(preset)


def test_custom_css_distinguishes_scroll_behavior_from_behavior():
    layer = {"custom_css": "html{scroll-behavior: smooth}"}
    assert ThemeDraftUpdate(theme_config=layer).theme_config == layer
    with pytest.raises(ValidationError, match="behavior:"):
        ThemeDraftUpdate(theme_config={"custom_css": "html{behavior: url(/x)}"})


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/a.png",
        "http://localhost:3000/a",
        "http://demo.localhost:3000/a",
        "http://127.0.0.1/a",
        "/a",
    ],
)
def test_allowed_css_url(url):
    layer = {"custom_css": f'body {{ background: url("{url}") }}'}
    assert validate_theme_config(layer) == layer


@pytest.mark.parametrize(
    ("css", "reason"),
    [
        ('@IMPORT "bad.css";', "@import"),
        (r'@\69mport "bad.css";', "@import"),
        ("</style>", "</style>"),
        ("<script>", "<script>"),
        ("a { width: expression(1) }", "expression"),
        ("url(javascript:alert(1))", "javascript"),
        ("url(vbscript:x)", "vbscript"),
        ("a { behavior: url(/x) }", "behavior"),
        ("a { -moz-binding: url(/x) }", "-moz-binding"),
        ('input[value^="a"] {}', "value"),
        ('*[value^="a"] {}', "value"),
        ('input:is([value^="a"]) {}', "value"),
        ('a { background: image-set("https://example.org/a.png" 1x) }', "image-set"),
        ('url("data:text/html,test")', "url"),
        ("url(//example.org/a)", "url"),
        ("url(https:///example.org/a)", "url"),
        ("url(https://:443/a)", "url"),
        ("url(https://example.org:99999/a)", "url"),
        ("url(http://demo.localhost.example.org/a)", "url"),
        ("url(http://localhost.example.org/a)", "url"),
        ("url(http://127.0.0.1@example.org/a)", "url"),
        ("é" * 25_000 + "a", "50,000"),
    ],
)
def test_invalid_custom_css(css, reason):
    with pytest.raises(ValidationError, match=reason):
        ThemeDraftUpdate(theme_config={"custom_css": css, "custom_css_enabled": False})


def test_custom_css_byte_limit():
    layer = {"custom_css": "/*" + "é" * 24_998 + "*/"}
    assert validate_theme_config(layer) == layer


def test_direct_writes_validate_the_same_schema_as_drafts():
    for model, fields in [
        (TenantUpdate, {}),
        (PopupCreate, {"name": "Example"}),
        (PopupUpdate, {}),
        (
            SalesFlowCreate,
            {"popup_id": uuid.uuid4(), "name": "Example", "slug": "example"},
        ),
        (SalesFlowUpdate, {}),
        (ThemeDraftUpdate, {}),
    ]:
        sparse = {"colors": {"primary_color": None}, "custom_css": _CUSTOM_CSS}
        assert model(**fields, theme_config=sparse).theme_config == sparse
        with pytest.raises(ValidationError, match="@import"):
            model(**fields, theme_config={"custom_css": "@import '/a.css';"})
        with pytest.raises(ValidationError, match="primary_color"):
            model(**fields, theme_config={"colors": {"primary_color": "url(x)"}})


@pytest.mark.parametrize(("preset_id", "config"), _PRESETS.items(), ids=_PRESETS)
def test_preset_validation_and_expansion(preset_id, config):
    assert validate_theme_config(config) == config
    assert merge_theme_configs({"preset": preset_id}) == config


def test_layer_overrides_and_suppresses_preset_and_inherited_tokens():
    parent = {"colors": {"accent_color": "#abc", "primary_color": "#123"}}
    child = {
        "preset": "clean_studio",
        "colors": {"accent_color": None, "primary_color": "#456"},
    }
    colors = merge_theme_configs(parent, child)["colors"]
    assert "accent_color" not in colors
    assert colors["primary_color"] == "#456"
    assert colors["mode"] == "light"


def test_inheritance_presets_and_suppression():
    tenant = {
        "preset": "editorial_serif",
        "colors": {"primary_color": "#112233"},
        "checkout_background_contexts": ["checkout", "groups"],
    }
    popup = {"colors": {"accent_color": "#ff5500"}, "shape": {"card_style": "glass"}}
    flow = {
        "colors": {"accent_color": None},
        "checkout_background_contexts": ["passes"],
    }
    effective = merge_theme_configs(tenant, popup, flow)
    assert effective["colors"]["primary_color"] == "#112233"
    assert "accent_color" not in effective["colors"]
    assert effective["typography"]["font_heading_family"] == "Fraunces"
    assert effective["shape"]["card_style"] == "glass"
    assert effective["shape"]["radius"] == "0.25rem"
    assert effective["checkout_background_contexts"] == ["passes"]
    assert merge_theme_configs(None, {}, {"shape": {}}, {"shape": None}) == {}
    assert popup["colors"]["accent_color"] == "#ff5500"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_theme_lifecycle(client: TestClient, db: Session):
    # The public list is capped at 100 rows. Isolate it from other tests'
    # gatherings and keep these publications out of shared tenant fixtures.
    suffix = uuid.uuid4().hex[:10]
    org = tenants_crud.create(db, TenantCreate(name=f"Theme {suffix}"))
    admin = Users(
        tenant_id=org.id, role=UserRole.ADMIN, email=f"theme-{suffix}@test.com"
    )
    db.add(admin)
    popup = Popups(
        name="Test themes",
        slug=f"theme-{uuid.uuid4().hex[:8]}",
        tenant_id=org.id,
        sale_type="direct",
        status="active",
        currency="USD",
    )
    db.add(popup)
    db.commit()
    flow = seed_default_steps(db, popup, sale_type="direct")
    headers = _auth(create_access_token(subject=admin.id, token_type="user"))
    public = {"X-Tenant-Id": str(org.id)}
    tenant_path = f"/api/v1/tenants/{org.id}"
    popup_path = f"/api/v1/popups/{popup.id}"
    flow_path = f"/api/v1/sales-flows/{flow.id}"
    runtime_path = f"/api/v1/checkout/{popup.slug}/{flow.slug}/runtime"
    layers = [
        (
            tenant_path,
            {
                "colors": {"primary_color": "#123", "accent_color": "#abc"},
                "radius": "6px",
                "custom_css": _CUSTOM_CSS,
            },
        ),
        (
            popup_path,
            {"colors": {"primary_color": "#456"}, "custom_css_enabled": False},
        ),
        (
            flow_path,
            {
                "colors": {"accent_color": None},
                "custom_css": None,
                "custom_css_enabled": None,
            },
        ),
    ]
    inherited = None
    for path, layer in layers:
        url = f"{path}/theme"
        assert client.get(url, headers=headers).json()["inherited"] == inherited
        invalid = client.put(
            f"{url}/draft",
            headers=headers,
            json={"theme_config": {"colors": {"primary_color": "bad"}}},
        )
        assert invalid.status_code == 422
        invalid_css = client.put(
            f"{url}/draft",
            headers=headers,
            json={"theme_config": {"custom_css": "</style>"}},
        )
        assert invalid_css.status_code == 422
        response = client.put(
            f"{url}/draft", headers=headers, json={"theme_config": layer}
        )
        assert response.status_code == 200, response.text
        state = response.json()
        assert state["draft"] == layer
        assert state["has_unpublished_changes"]
        assert state["effective_draft"] == merge_theme_configs(inherited, layer)
        assert state["effective_published"] == inherited
        assert client.get(url, headers=headers).json() == state
        if path != flow_path:
            child = client.get(f"{flow_path}/theme", headers=headers).json()
            assert child["inherited"] == child["effective_draft"] == inherited
        projection = client.get(path, headers=headers)
        assert projection.status_code == 200, projection.text
        assert "theme_draft_config" not in projection.json()
        assert projection.json()["theme_config"] is None
        runtime = client.get(runtime_path, headers=public)
        assert runtime.status_code == 200, runtime.text
        assert runtime.json()["theme_config"] == inherited
        assert "theme_draft_config" not in runtime.text
        tenant = client.get(f"/api/v1/tenants/public/{org.slug}").json()
        assert "theme_draft_config" not in tenant
        assert tenant["theme_config"] == (None if path == tenant_path else layers[0][1])
        popups = client.get("/api/v1/popups/public/list", headers=public).json()
        listed = next(p for p in popups if p["id"] == str(popup.id))
        assert "theme_draft_config" not in listed
        assert listed["theme_config"] == (layers[1][1] if path == flow_path else None)

        with patch.object(domain_cache, "invalidate") as invalidate:
            published = client.post(f"{url}/publish", headers=headers).json()
            if path == tenant_path:
                invalidate.assert_any_call(f"{org.slug}.{settings.PORTAL_DOMAIN}")
        inherited = state["effective_draft"]
        assert published["published"] == layer
        assert published["draft"] is None
        assert (
            published["effective_published"]
            == published["effective_draft"]
            == inherited
        )
        assert not published["has_unpublished_changes"]
        assert client.post(f"{url}/publish", headers=headers).json() == published
        client.put(
            f"{url}/draft",
            headers=headers,
            json={"theme_config": {"radius": "10px"}},
        )
        assert client.delete(f"{url}/draft", headers=headers).json() == published

    assert client.get(runtime_path, headers=public).json()["theme_config"] == {
        "colors": {"primary_color": "#456"},
        "radius": "6px",
    }

    # Reset children first so each preview must fall back to its live parents.
    for path, layer in reversed(layers):
        url = f"{path}/theme"
        live = client.get(url, headers=headers).json()
        same = client.put(
            f"{url}/draft", headers=headers, json={"theme_config": layer}
        ).json()
        assert same["has_unpublished_changes"]
        assert (
            client.put(
                f"{url}/draft", headers=headers, json={"theme_config": None}
            ).json()
            == live
        )

        reset = client.put(
            f"{url}/draft", headers=headers, json={"theme_config": {}}
        ).json()
        assert reset["draft"] == {}
        assert reset["has_unpublished_changes"]
        assert reset["published"] == layer
        assert reset["effective_published"] == live["effective_published"]
        assert reset["effective_draft"] == live["inherited"]
        assert client.get(url, headers=headers).json() == reset

        cleared = client.post(f"{url}/publish", headers=headers).json()
        assert cleared["published"] is None
        assert cleared["draft"] is None
        assert not cleared["has_unpublished_changes"]
        assert (
            cleared["effective_published"]
            == cleared["effective_draft"]
            == live["inherited"]
        )
        assert client.get(url, headers=headers).json() == cleared
        assert (
            client.get(runtime_path, headers=public).json()["theme_config"]
            == live["inherited"]
        )


def test_theme_permissions(
    client: TestClient,
    db: Session,
    tenant_a: Tenants,
    popup_tenant_a: Popups,
    superadmin_token: str,
    admin_token_tenant_b: str,
    operator_token_tenant_a: str,
    viewer_token_tenant_a: str,
):
    flow_id = default_flow_id(db, popup_tenant_a.id)
    body = {"theme_config": {"radius": "4px"}}
    for path in (
        f"tenants/{tenant_a.id}",
        f"popups/{popup_tenant_a.id}",
        f"sales-flows/{flow_id}",
    ):
        url = f"/api/v1/{path}/theme"
        headers = {**_auth(superadmin_token), "X-Tenant-Id": str(tenant_a.id)}
        assert client.get(url, headers=headers).status_code == 200
        for token in (
            operator_token_tenant_a,
            viewer_token_tenant_a,
            admin_token_tenant_b,
        ):
            headers = {**_auth(token), "X-Tenant-Id": str(tenant_a.id)}
            for method, suffix in [
                ("GET", ""),
                ("PUT", "/draft"),
                ("POST", "/publish"),
                ("DELETE", "/draft"),
            ]:
                response = client.request(
                    method,
                    url + suffix,
                    headers=headers,
                    json=body if method == "PUT" else None,
                )
                assert response.status_code in (
                    {403, 404} if token == admin_token_tenant_b else {403}
                )
    assert (
        client.patch(
            f"/api/v1/popups/{popup_tenant_a.id}",
            headers=_auth(operator_token_tenant_a),
            json=body,
        ).status_code
        == 403
    )
    # Sales flow writes (theme included) are admin-only too.
    flow_url = f"/api/v1/sales-flows/{flow_id}"
    response = client.patch(flow_url, headers=_auth(operator_token_tenant_a), json=body)
    assert response.status_code == 403


def test_tenant_projection_cache(
    client: TestClient, db: Session, superadmin_token: str
):
    slug = f"cache-{uuid.uuid4().hex[:8]}"
    tenant = Tenants(name="Cache", slug=slug, custom_domain=f"{slug}.example.org")
    db.add(tenant)
    db.commit()
    with patch.object(
        image_ingestion.ImageIngestionService,
        "ingest_url",
        return_value="https://cdn.example/logo",
    ):
        for key, value in [
            ("theme_config", {"radius": "2px"}),
            ("name", "New name"),
            ("logo_url", "https://example.org/logo"),
            ("icon_url", "https://example.org/icon"),
            ("image_url", "https://example.org/image"),
            ("ga_measurement_id", "G-TEST"),
            ("ga_tracking_enabled", True),
        ]:
            with patch.object(domain_cache, "invalidate") as invalidate:
                response = client.patch(
                    f"/api/v1/tenants/{tenant.id}",
                    headers=_auth(superadmin_token),
                    json={key: value},
                )
                assert response.status_code == 200, response.text
                invalidate.assert_any_call(tenant.custom_domain)
                invalidate.assert_any_call(f"{slug}.{settings.PORTAL_DOMAIN}")


def test_image_ingestion_constructs_httpx_timeout(monkeypatch: pytest.MonkeyPatch):
    def respond(request: httpx.Request):
        assert request.extensions["timeout"] == {
            "connect": image_ingestion.CONNECT_TIMEOUT,
            "read": image_ingestion.READ_TIMEOUT,
            "write": image_ingestion.TOTAL_FETCH_BUDGET,
            "pool": image_ingestion.TOTAL_FETCH_BUDGET,
        }
        return httpx.Response(200, content=b"image")

    monkeypatch.setattr(
        image_ingestion, "PinnedIPTransport", lambda *_: httpx.MockTransport(respond)
    )
    _, body = asyncio.run(
        image_ingestion._fetch_http(
            "https://example.org/file", "192.0.2.1", "example.org"
        )
    )
    assert body == b"image"
