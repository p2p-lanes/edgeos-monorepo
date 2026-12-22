import type { ThemeConfig } from "@edgeos/shared-theme"
import { describe, expect, it } from "vitest"
import { isSidebarSurfaceDark, resolveThemeLogoUrl } from "./theme-logo"

const LIGHT = "https://cdn.example.com/logo-light.png"
const DARK = "https://cdn.example.com/logo-dark.png"
const TENANT = "https://cdn.example.com/tenant.png"

function theme(
  mode: "light" | "dark" | undefined,
  branding: ThemeConfig["branding"],
): ThemeConfig {
  return { colors: mode ? { mode } : undefined, branding }
}

describe("resolveThemeLogoUrl", () => {
  it("uses the light logo on light (and unset) themes", () => {
    const branding = { logo_light_url: LIGHT, logo_dark_url: DARK }
    expect(resolveThemeLogoUrl(theme("light", branding), TENANT)).toBe(LIGHT)
    expect(resolveThemeLogoUrl(theme(undefined, branding), TENANT)).toBe(LIGHT)
  })

  it("uses the dark logo on dark themes", () => {
    expect(
      resolveThemeLogoUrl(
        theme("dark", { logo_light_url: LIGHT, logo_dark_url: DARK }),
        TENANT,
      ),
    ).toBe(DARK)
  })

  it("falls back to the other mode's logo before the tenant's", () => {
    expect(
      resolveThemeLogoUrl(theme("dark", { logo_light_url: LIGHT }), TENANT),
    ).toBe(LIGHT)
    expect(
      resolveThemeLogoUrl(theme("light", { logo_dark_url: DARK }), TENANT),
    ).toBe(DARK)
  })

  it("falls back to the organization logo when the theme sets none", () => {
    expect(resolveThemeLogoUrl({}, TENANT)).toBe(TENANT)
    expect(resolveThemeLogoUrl(null, TENANT)).toBe(TENANT)
    expect(resolveThemeLogoUrl(theme("dark", {}), TENANT)).toBe(TENANT)
  })

  it("returns null when nothing is configured", () => {
    expect(resolveThemeLogoUrl({}, null)).toBeNull()
    expect(resolveThemeLogoUrl(undefined)).toBeNull()
  })

  it("trims URLs and skips blank or unsafe ones", () => {
    expect(
      resolveThemeLogoUrl(theme("light", { logo_light_url: `  ${LIGHT}  ` })),
    ).toBe(LIGHT)
    expect(
      resolveThemeLogoUrl(
        theme("light", {
          logo_light_url: "javascript:alert(1)",
          logo_dark_url: "   ",
        }),
        TENANT,
      ),
    ).toBe(TENANT)
    expect(
      resolveThemeLogoUrl(theme("light", { logo_light_url: "/brand.svg" })),
    ).toBe("/brand.svg")
  })
})

describe("dark sidebar surfaces", () => {
  const branding = { logo_light_url: LIGHT, logo_dark_url: DARK }

  it("treats a dark sidebar colour as dark even on a light theme", () => {
    const config: ThemeConfig = {
      colors: { mode: "light", sidebar_background_color: "#0d0d16" },
      branding,
    }
    expect(isSidebarSurfaceDark(config)).toBe(true)
    expect(resolveThemeLogoUrl(config, TENANT, { darkSurface: true })).toBe(
      DARK,
    )
  })

  it("treats a light sidebar colour as light even on a dark theme", () => {
    expect(
      isSidebarSurfaceDark({
        colors: { mode: "dark", sidebar_background_color: "#f8fafc" },
      }),
    ).toBe(false)
  })

  it("follows the colour mode without an explicit sidebar colour", () => {
    expect(isSidebarSurfaceDark({ colors: { mode: "dark" } })).toBe(true)
    expect(isSidebarSurfaceDark({ colors: { mode: "light" } })).toBe(false)
    expect(isSidebarSurfaceDark(undefined)).toBe(false)
  })
})
