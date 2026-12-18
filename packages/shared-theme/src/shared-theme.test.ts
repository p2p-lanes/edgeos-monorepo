import { describe, expect, it } from "vitest"
import {
  buildAmbientGradient,
  buildCustomCssStyleSheet,
  buildGoogleFontsUrl,
  buildTextureBackground,
  contrastRatio,
  EDGEOS_CSS_HOOKS,
  extractThemeFontFamilies,
  getThemePreset,
  meetsWcagAA,
  mergeOntoResolvedTheme,
  mergeThemeConfigs,
  pickReadableForeground,
  resolveThemeCssVars,
  resolveThemeDataAttributes,
  sanitizeCustomCss,
  THEME_PRESETS,
  TEXTURE_DEFINITIONS,
  themeCssVarsToStyleString,
  toCssFontFamily,
} from "./index"

describe("shared-theme merge & inheritance", () => {
  it("merges tenant defaults, popup overrides, and sales flow overrides", () => {
    const merged = mergeThemeConfigs(
      {
        preset: "editorial_serif",
        colors: { primary_color: "#112233" },
      },
      {
        colors: { accent_color: "#ff5500" },
        shape: { card_style: "glass" },
      },
      {
        colors: { checkout_navbar_bg: "#000000" },
      },
    )

    expect(merged.colors?.primary_color).toBe("#112233")
    expect(merged.colors?.accent_color).toBe("#ff5500")
    expect(merged.colors?.checkout_navbar_bg).toBe("#000000")
    expect(merged.typography?.font_heading_family).toBe("Fraunces")
    expect(merged.shape?.card_style).toBe("glass")
    expect(merged.shape?.radius).toBe("0.25rem")
  })

  it("allows explicit null to suppress an inherited field", () => {
    const merged = mergeThemeConfigs(
      { colors: { primary_color: "#112233", accent_color: "#ff0000" } },
      {
        colors: {
          accent_color: null as unknown as string,
        },
      },
    )
    expect(merged.colors?.primary_color).toBe("#112233")
    expect(merged.colors?.accent_color).toBeUndefined()
  })

  it("inherits layout.hero_image_fit and lets a higher layer reset it with null", () => {
    const tenant = { layout: { hero_image_fit: "contain" as const } }
    expect(mergeThemeConfigs(tenant, {}).layout?.hero_image_fit).toBe(
      "contain",
    )
    expect(
      mergeThemeConfigs(tenant, { layout: { hero_image_fit: "hidden" } })
        .layout?.hero_image_fit,
    ).toBe("hidden")
    expect(
      mergeThemeConfigs(tenant, { layout: { hero_image_fit: null } }).layout
        ?.hero_image_fit,
    ).toBeUndefined()
  })
})

describe("shared-theme contrast", () => {
  it("computes WCAG contrast ratios accurately", () => {
    expect(contrastRatio("#000000", "#ffffff")).toBeCloseTo(21, 1)
    expect(meetsWcagAA("#000000", "#ffffff")).toBe(true)
    expect(meetsWcagAA("#cccccc", "#ffffff")).toBe(false)
  })

  it("picks dark foreground on bright backgrounds and light foreground on dark backgrounds", () => {
    expect(pickReadableForeground("#fbbf24")).toBe("#0f172a")
    expect(pickReadableForeground("#0f172a")).toBe("#ffffff")
  })
})

describe("shared-theme resolve & SSR CSS serialization", () => {
  it("resolves CSS custom properties including status tokens, sidebar, typography, and shape", () => {
    const vars = resolveThemeCssVars({
      preset: "midnight_neon",
      colors: { primary_color: "#7c3aed" },
    })

    expect(vars["--primary"]).toBe("#7c3aed")
    expect(vars["--background"]).toBe("#09090f")
    expect(vars["--sidebar"]).toBe("#0d0d16")
    expect(vars["--success"]).toBe("#22c55e")
    expect(vars["--theme-font-heading-scale"]).toBe("1.6")
    expect(vars["--theme-font-family"]).toContain("Space Grotesk")
    expect(vars["--theme-font-mono-family"]).toContain("JetBrains Mono")
    expect(vars["--radius"]).toBe("0.625rem")
    expect(vars["--border-radius"]).toBe("1rem")
  })

  it("serializes safe CSS custom properties and drops unsafe values", () => {
    const css = themeCssVarsToStyleString({
      "--primary": "#1d4ed8",
      "--evil": "red; } body { display: none",
      bad_prop: "blue",
    })
    expect(css).toBe(":root{--primary:#1d4ed8}")
  })

  it("resolves data attributes and font families from preset", () => {
    const attrs = resolveThemeDataAttributes({ preset: "brutalist_mono" })
    expect(attrs.mode).toBe("light")
    expect(attrs.cardStyle).toBe("brutalist")
    expect(attrs.density).toBe("compact")

    const families = extractThemeFontFamilies({ preset: "brutalist_mono" })
    expect(families).toEqual(["IBM Plex Mono", "Syne", "IBM Plex Mono"])
    expect(buildGoogleFontsUrl(families)).toContain("family=IBM+Plex+Mono:")
    expect(toCssFontFamily("Syne")).toBe('"Syne", system-ui, sans-serif')
    expect(toCssFontFamily("Bad;Font{}")).toBeNull()
  })
})

describe("shared-theme presets & textures", () => {
  it("provides 8 curated presets and 8 procedural SVG textures", () => {
    expect(THEME_PRESETS).toHaveLength(8)
    expect(getThemePreset("festival_botanical")?.name).toBe(
      "Festival Botanical",
    )
    expect(TEXTURE_DEFINITIONS).toHaveLength(8)

    for (const def of TEXTURE_DEFINITIONS) {
      const bg = buildTextureBackground(def.id, {
        tint: "#334155",
        scale: def.defaultScale,
      })
      expect(bg.backgroundImage).toMatch(/^url\("data:image\/svg\+xml,/)
    }

    expect(buildAmbientGradient("aurora", 30)).toContain("radial-gradient")
  })
})

describe("mergeOntoResolvedTheme", () => {
  it("keeps a parent's null suppression when a merged theme is merged again", () => {
    const merged = mergeThemeConfigs(
      { preset: "midnight_neon" },
      { colors: { accent_color: null as unknown as string } },
    )
    expect(merged.colors?.accent_color).toBeUndefined()
    expect(mergeOntoResolvedTheme(merged).colors?.accent_color).toBeUndefined()
    expect(merged.preset).toBe("midnight_neon")
  })

  it("matches merging every raw layer at once", () => {
    const tenant = { preset: "midnight_neon" as const }
    const popup = { colors: { accent_color: null as unknown as string } }
    const flow = { shape: { radius: "4px" } }
    expect(
      mergeOntoResolvedTheme(mergeThemeConfigs(tenant, popup), flow),
    ).toEqual(mergeThemeConfigs(tenant, popup, flow))
  })
})

describe("shared-theme custom CSS sanitization", () => {
  it("strips dangerous constructs while preserving valid agent/admin CSS", () => {
    const raw = `
      @import url("https://evil.test/x.css");
      [data-edgeos-part="card"] { border-radius: 24px; backdrop-filter: blur(16px); }
      input[value^="s"] { background: url("https://evil.test/leak"); }
      .x { width: expression(alert(1)); }
      </style><script>alert(1)</script>
    `
    const result = sanitizeCustomCss(raw)
    expect(result.css).toContain('[data-edgeos-part="card"]')
    expect(result.css).not.toContain("@import")
    expect(result.css).not.toContain("</style")
    expect(result.css).not.toContain("<script")
    expect(result.css).not.toContain("expression(")
    expect(result.css).not.toContain('input[value^="s"]')
    expect(result.warnings.length).toBeGreaterThanOrEqual(4)
  })

  it("removes payloads rebuilt by stripping a nested forbidden string", () => {
    for (const raw of [
      "</sty</sty@import a;lele>",
      "</sc<scriptript>",
      "a { b: 1 } </</stylestyle>",
    ]) {
      const { css } = sanitizeCustomCss(raw)
      expect(css.toLowerCase()).not.toContain("</style")
      expect(css.toLowerCase()).not.toContain("</script")
      expect(css.toLowerCase()).not.toContain("<script")
      expect(css).not.toContain("</")
    }
  })

  it("blocks every [value] attribute selector and image-set()", () => {
    for (const raw of [
      '*[value^="a"] { color: red }',
      'input:is([value^="a"]) { color: red }',
      'a { background: image-set("https://evil.test/a.png" 1x) }',
    ]) {
      const { css } = sanitizeCustomCss(raw)
      expect(css).not.toMatch(/\[\s*value\s*[\^$*~|]?=/i)
      expect(css).not.toMatch(/image-set\s*\(/i)
    }
  })

  it("respects custom_css_enabled kill-switch and exposes stable DOM hooks", () => {
    expect(
      buildCustomCssStyleSheet('[data-edgeos-part="sidebar"] { opacity: 0.9; }', false),
    ).toBe("")
    expect(
      buildCustomCssStyleSheet('[data-edgeos-part="sidebar"] { opacity: 0.9; }', true),
    ).toContain('[data-edgeos-part="sidebar"]')
    expect(EDGEOS_CSS_HOOKS.length).toBeGreaterThanOrEqual(8)
    expect(EDGEOS_CSS_HOOKS.map((hook) => hook.selector)).toContain(
      '[data-edgeos-part="event-card-image"]',
    )
  })

  it("preserves valid scroll-behavior: smooth while stripping legacy behavior:", () => {
    const raw = `
      html { scroll-behavior: smooth; }
      .bad { behavior: url(evil.htc); }
    `
    const result = sanitizeCustomCss(raw)
    expect(result.css).toContain("scroll-behavior: smooth")
    expect(result.css).not.toMatch(/(^|[;{\s])behavior\s*:/i)
  })

  it("supports HSL colors in contrast and sparse independent color overrides", () => {
    expect(pickReadableForeground("hsl(0, 0%, 100%)")).toBe("#0f172a")
    expect(pickReadableForeground("hsl(220, 40%, 10%)")).toBe("#ffffff")

    const sparseVars = resolveThemeCssVars({
      colors: {
        accent_color: "#ff5500",
        checkout_watermark_color: "rgba(0, 0, 0, 0.1)",
        input_color: "#334155",
      },
    })
    expect(sparseVars["--accent"]).toBe("#ff5500")
    expect(sparseVars["--checkout-watermark"]).toBe("rgba(0, 0, 0, 0.1)")
    expect(sparseVars["--input"]).toBe("#334155")
  })

  it("does not resurrect suppressed preset tokens when alreadyExpanded is true", () => {
    const merged = mergeThemeConfigs(
      { preset: "editorial_serif" },
      { colors: { accent_color: null as unknown as string } },
    )
    expect(merged.colors?.accent_color).toBeUndefined()
    const vars = resolveThemeCssVars(merged, { alreadyExpanded: true })
    expect(vars["--accent"]).not.toBe("#b45309")
  })
})
