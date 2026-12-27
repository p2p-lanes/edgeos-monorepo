import { describe, expect, it } from "vitest"
import {
  buildThemeStyleSheet,
  getTenantThemeConfig,
  resolveThemeRuntime,
} from "./theme-runtime"

describe("getTenantThemeConfig", () => {
  it("reads theme_config when present and tolerates its absence", () => {
    const theme = { colors: { primary_color: "#123456" } }
    expect(getTenantThemeConfig({ theme_config: theme })).toBe(theme)
    expect(getTenantThemeConfig({ name: "Demo" })).toBeNull()
    expect(getTenantThemeConfig(null)).toBeNull()
    expect(getTenantThemeConfig({ theme_config: "oops" })).toBeNull()
  })
})

describe("resolveThemeRuntime", () => {
  it("is inert for an unconfigured tenant", () => {
    const runtime = resolveThemeRuntime(null)
    expect(runtime.vars).toEqual({})
    expect(runtime.dataAttributes).toEqual({})
    expect(runtime.isDark).toBe(false)
    expect(runtime.googleFontsUrl).toBeNull()
    expect(buildThemeStyleSheet(runtime.vars)).toBe("")
  })

  it("derives attributes, dark mode and fonts for the SSR render", () => {
    const runtime = resolveThemeRuntime({
      colors: { mode: "dark", primary_color: "#ff8800" },
      typography: { font_family: "Inter", uppercase_eyebrows: true },
      shape: { card_style: "glass", button_style: "outline", density: "airy" },
      layout: { portal_shell: "floating_sidebar", content_width: "focused" },
    })
    expect(runtime.isDark).toBe(true)
    expect(runtime.dataAttributes).toMatchObject({
      "data-card-style": "glass",
      "data-button-style": "outline",
      "data-density": "airy",
      "data-portal-shell": "floating_sidebar",
      "data-uppercase-eyebrows": "true",
      "data-theme-palette": "custom",
    })
    expect(runtime.vars["--portal-content-max-width"]).toBe("48rem")
    expect(runtime.googleFontsUrl).toContain("family=Inter:")
  })
})

describe("buildThemeStyleSheet", () => {
  it("emits root variables plus the body font and base size", () => {
    const css = buildThemeStyleSheet({
      "--primary": "#ff8800",
      "--theme-font-family": '"Inter", system-ui, sans-serif',
      "--theme-font-base-size": "17px",
    })
    expect(css).toContain(":root:root{--primary:#ff8800;")
    expect(css).toContain('--font-sans:"Inter", system-ui, sans-serif')
    expect(css).toContain(":root body{font-family:var(--theme-font-family)}")
    expect(css).toContain(":root:root{font-size:var(--theme-font-base-size)}")
  })

  it("drops declarations that could break out of the style block", () => {
    const css = buildThemeStyleSheet({
      "--primary": "red}</style><script>alert(1)</script>",
      "--accent": "#00ff00",
    })
    expect(css).not.toContain("<")
    expect(css).not.toContain("alert")
    expect(css).toContain("--accent:#00ff00")
  })
})
