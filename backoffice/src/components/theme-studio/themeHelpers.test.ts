import { mergeThemeConfigs, type ThemeConfig } from "@edgeos/shared-theme"
import { describe, expect, it } from "vitest"
import {
  buildLivePortalPreviewUrl,
  buildStudioPreviewIframeUrl,
} from "./preview/LivePortalFrame"
import {
  applyFontPairing,
  applyRadiusPreset,
  CURATED_FONT_PAIRINGS,
  cleanThemeConfig,
  computeEffectiveTheme,
  hasScopeOverrides,
  hasSectionOverride,
  parseColorString,
  resetSectionInLayer,
  SHAPE_RADIUS_PRESETS,
  setColorIn,
} from "./themeHelpers"

describe("themeHelpers — scope inheritance & sanitization", () => {
  it("computes effective theme by merging inherited preset layer with child overrides", () => {
    // The backend sends `inherited` already merged (preset expanded).
    const inherited = mergeThemeConfigs({
      schema_version: 2,
      preset: "editorial_serif",
      branding: { footer_text: "Edge City Org" },
    })
    const popupDraft: ThemeConfig = {
      colors: { primary_color: "#2563eb" },
      layout: { portal_shell: "floating_sidebar" },
    }

    const effective = computeEffectiveTheme(inherited, popupDraft)

    // Child override wins
    expect(effective.colors?.primary_color).toBe("#2563eb")
    expect(effective.layout?.portal_shell).toBe("floating_sidebar")
    // Preset tokens & org branding flow through from inherited layer
    expect(effective.typography?.font_heading_family).toBe("Fraunces")
    expect(effective.branding?.footer_text).toBe("Edge City Org")
  })

  it("allows child scope to override inherited preset with another preset", () => {
    const inherited: ThemeConfig = { preset: "clean_studio" }
    const child: ThemeConfig = { preset: "midnight_neon" }

    const effective = computeEffectiveTheme(inherited, child)
    expect(effective.colors?.mode).toBe("dark")
    expect(effective.shape?.card_style).toBe("glass")
    expect(effective.colors?.primary_color).toBe("#8b5cf6")
  })

  it("cleans empty strings and empty nested objects before saving, returning {} when empty and preserving explicit nested nulls", () => {
    expect(cleanThemeConfig({})).toEqual({})
    expect(
      cleanThemeConfig({
        schema_version: 2,
        colors: { primary_color: "" },
        typography: { font_family: "   " },
        branding: {},
      }),
    ).toEqual({})

    expect(
      cleanThemeConfig({
        colors: { primary_color: " #ff0000 ", accent_color: "" },
        typography: { font_heading_family: "Fraunces" },
      }),
    ).toEqual({
      schema_version: 2,
      colors: { primary_color: "#ff0000" },
      typography: { font_heading_family: "Fraunces" },
    })

    // Explicit nested null suppressions must not be stripped
    expect(
      cleanThemeConfig({
        colors: {
          primary_color: null as unknown as string,
          accent_color: "",
        },
      }),
    ).toEqual({
      schema_version: 2,
      colors: { primary_color: null },
    })
  })

  it("applies radius presets to shape.* without writing legacy top-level keys", () => {
    const soft = SHAPE_RADIUS_PRESETS.find((p) => p.id === "soft")!
    const next = applyRadiusPreset(
      { radius: "4px", border_radius: "6px", shape: { card_style: "glass" } },
      soft,
    )
    expect(next.radius).toBeUndefined()
    expect(next.border_radius).toBeUndefined()
    expect(next.shape).toEqual({
      card_style: "glass",
      radius: "14px",
      border_radius: "20px",
    })
  })

  it("applies font pairings and clears stale font_mono_family when switching to a non-mono pairing", () => {
    const tech = CURATED_FONT_PAIRINGS.find((p) => p.id === "futuristic_tech")!
    const editorial = CURATED_FONT_PAIRINGS.find(
      (p) => p.id === "editorial_literary",
    )!

    const withMono = applyFontPairing({}, tech)
    expect(withMono.typography?.font_mono_family).toBe("JetBrains Mono")

    const withoutMono = applyFontPairing(withMono, editorial)
    expect(withoutMono.typography?.font_heading_family).toBe("Fraunces")
    expect(withoutMono.typography?.font_family).toBe("Plus Jakarta Sans")
    expect(withoutMono.typography?.font_mono_family).toBeUndefined()
  })

  it("sets and clears colors via setColorIn and parses HSL/RGB/hex strings", () => {
    const updated = setColorIn({}, "primary_color", "#2563eb")
    expect(updated.colors?.primary_color).toBe("#2563eb")
    const cleared = setColorIn(updated, "primary_color", undefined)
    expect(cleared.colors?.primary_color).toBeUndefined()

    expect(parseColorString("hsl(0, 100%, 50%)")).toEqual({
      hex: "#ff0000",
      alpha: 1,
      rgba: { r: 255, g: 0, b: 0, a: 1 },
    })
    expect(parseColorString("hsla(120, 100%, 50%, 0.5)")).toEqual({
      hex: "#00ff00",
      alpha: 0.5,
      rgba: { r: 0, g: 255, b: 0, a: 0.5 },
    })
  })

  it("detects and resets section-level overrides", () => {
    const layer: ThemeConfig = {
      colors: { primary_color: "#123456" },
      shape: { radius: "14px", card_style: "glass" },
      radius: "14px",
      layout: { portal_shell: "top_nav" },
      checkout_shell: "stepper",
    }

    expect(hasScopeOverrides(layer)).toBe(true)
    expect(hasSectionOverride(layer, "colors")).toBe(true)
    expect(hasSectionOverride(layer, "shape")).toBe(true)
    expect(hasSectionOverride(layer, "typography")).toBe(false)

    const withoutShape = resetSectionInLayer(layer, "shape")
    expect(hasSectionOverride(withoutShape, "shape")).toBe(false)
    expect(withoutShape.radius).toBeUndefined()
    expect(hasSectionOverride(withoutShape, "colors")).toBe(true)

    const withoutLayout = resetSectionInLayer(withoutShape, "layout")
    expect(hasSectionOverride(withoutLayout, "layout")).toBe(false)
    expect(withoutLayout.checkout_shell).toBeUndefined()
  })

  it("preserves custom_css and custom_css_enabled cleanly in cleanThemeConfig and section helpers", () => {
    expect(
      cleanThemeConfig({
        custom_css: '  [data-edgeos-part="card"] { box-shadow: none; }  ',
        custom_css_enabled: false,
      }),
    ).toEqual({
      schema_version: 2,
      custom_css: '[data-edgeos-part="card"] { box-shadow: none; }',
      custom_css_enabled: false,
    })

    // Blank custom_css is pruned, while explicit kill-switch (false) is preserved
    expect(
      cleanThemeConfig({
        custom_css: "   ",
        custom_css_enabled: false,
      }),
    ).toEqual({
      schema_version: 2,
      custom_css_enabled: false,
    })

    const layer: ThemeConfig = {
      custom_css: '[data-edgeos-part="sidebar"] { opacity: 0.95; }',
      custom_css_enabled: true,
    }
    expect(hasSectionOverride(layer, "custom_css")).toBe(true)

    const cleared = resetSectionInLayer(layer, "custom_css")
    expect(hasSectionOverride(cleared, "custom_css")).toBe(false)
    expect(cleared.custom_css).toBeUndefined()
    expect(cleared.custom_css_enabled).toBeUndefined()
  })

  it("preserves checkout_watermark_visible in cleanThemeConfig and colors section helpers", () => {
    expect(
      cleanThemeConfig({
        checkout_watermark_visible: false,
      }),
    ).toEqual({
      schema_version: 2,
      checkout_watermark_visible: false,
    })

    const layer: ThemeConfig = {
      checkout_watermark_visible: false,
    }
    expect(hasScopeOverrides(layer)).toBe(true)
    expect(hasSectionOverride(layer, "colors")).toBe(true)

    const cleared = resetSectionInLayer(layer, "colors")
    expect(hasSectionOverride(cleared, "colors")).toBe(false)
    expect(cleared.checkout_watermark_visible).toBeUndefined()
  })

  it("builds studio_preview=1 portal URLs for all 9 preview pages", () => {
    const info = {
      name: "Edge Esmeralda",
      slug: "esmeralda",
      flowSlug: "early-bird",
    }
    expect(buildStudioPreviewIframeUrl("http://demo.localhost:3000/")).toBe(
      "http://demo.localhost:3000/studio-preview?studio_preview=1",
    )
    expect(
      buildLivePortalPreviewUrl("http://demo.localhost:3000", "home", info),
    ).toBe("http://demo.localhost:3000/portal/esmeralda?studio_preview=1")
    expect(
      buildLivePortalPreviewUrl("http://demo.localhost:3000", "login", info),
    ).toBe("http://demo.localhost:3000/auth?studio_preview=1")
    expect(
      buildLivePortalPreviewUrl(
        "http://demo.localhost:3000",
        "application",
        info,
      ),
    ).toBe(
      "http://demo.localhost:3000/portal/esmeralda/application?studio_preview=1",
    )
    expect(
      buildLivePortalPreviewUrl("http://demo.localhost:3000", "passes", info),
    ).toBe(
      "http://demo.localhost:3000/portal/esmeralda/passes?studio_preview=1",
    )
    expect(
      buildLivePortalPreviewUrl("http://demo.localhost:3000", "events", info),
    ).toBe(
      "http://demo.localhost:3000/portal/esmeralda/events?studio_preview=1",
    )
    expect(
      buildLivePortalPreviewUrl(
        "http://demo.localhost:3000",
        "directory",
        info,
      ),
    ).toBe(
      "http://demo.localhost:3000/portal/esmeralda/attendees?studio_preview=1",
    )
    expect(
      buildLivePortalPreviewUrl("http://demo.localhost:3000", "checkout", info),
    ).toBe(
      "http://demo.localhost:3000/checkout/esmeralda/early-bird?studio_preview=1",
    )
    expect(
      buildLivePortalPreviewUrl(
        "http://demo.localhost:3000",
        "thank-you",
        info,
      ),
    ).toBe(
      "http://demo.localhost:3000/checkout/esmeralda/thank-you?studio_preview=1",
    )
    expect(
      buildLivePortalPreviewUrl(
        "http://demo.localhost:3000",
        "coming-soon",
        info,
      ),
    ).toBe("http://demo.localhost:3000/coming-soon?studio_preview=1")
  })

  it("keeps a parent's null suppression of a preset token", () => {
    const inherited = mergeThemeConfigs(
      { preset: "midnight_neon" },
      { colors: { accent_color: null as unknown as string } },
    )

    const effective = computeEffectiveTheme(inherited, {
      shape: { radius: "4px" },
    })

    expect(effective.colors?.accent_color).toBeUndefined()
    expect(effective.shape?.radius).toBe("4px")
  })
})
