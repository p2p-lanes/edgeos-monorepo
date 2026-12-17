/**
 * Portal glue around `@edgeos/shared-theme`: turns a (merged) ThemeConfig into
 * everything the portal paints with — CSS custom properties, the data
 * attributes that drive card/button/density/shell styles in globals.css, the
 * `.dark` toggle and the Google Fonts stylesheet.
 *
 * Shared by the root layout (SSR, so the first paint is already branded) and
 * ThemeProvider (client, which layers the gathering theme on top, or swaps in
 * the studio's live preview), so both always emit the same attributes for the
 * same theme.
 */

import {
  buildGoogleFontsUrl,
  extractThemeFontFamilies,
  type ResolveThemeOptions,
  resolveThemeCssVars,
  resolveThemeDataAttributes,
  type ThemeConfig,
  type ThemeDataAttributes,
  themeCssVarsToStyleString,
} from "@edgeos/shared-theme"

export type { ThemeConfig } from "@edgeos/shared-theme"

/** `<style>` the root layout renders with the tenant's theme (SSR). */
export const TENANT_THEME_ELEMENT_ID = "edgeos-tenant-theme"

/** Every data attribute the theme may set, so a provider can restore them. */
export const THEME_DATA_ATTRIBUTE_NAMES = [
  "data-card-style",
  "data-button-style",
  "data-density",
  "data-portal-shell",
  "data-uppercase-eyebrows",
  "data-theme-palette",
  "data-heading-weight",
  "data-heading-tracking",
  "data-heading-scale",
  "data-badge-style",
  "data-checkout-watermark",
] as const

export type ThemeDataAttributeName = (typeof THEME_DATA_ATTRIBUTE_NAMES)[number]

export interface ThemeRuntime {
  /** CSS custom properties, already sanitized by the shared resolver. */
  vars: Record<string, string>
  attrs: ThemeDataAttributes
  /** `data-*` attributes to put on <html> or the local scope wrapper. */
  dataAttributes: Partial<Record<ThemeDataAttributeName, string>>
  isDark: boolean
  googleFontsUrl: string | null
}

/**
 * The tenant's `theme_config` as a ThemeConfig, or null when it has none (or
 * it is not an object). Accepts any tenant-shaped value (the generated
 * `TenantPublic`, test fixtures), so callers need no cast.
 */
export function getTenantThemeConfig(tenant: unknown): ThemeConfig | null {
  const value = (tenant as { theme_config?: unknown } | null | undefined)
    ?.theme_config
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as ThemeConfig)
    : null
}

const PALETTE_SIGNAL_VARS = ["--background", "--primary", "--sidebar"]

/**
 * Pass `{ alreadyExpanded: true }` for a theme produced by `mergeThemeConfigs`
 * so declared presets are not expanded again (which would resurrect tokens a
 * higher layer suppressed with `null`).
 */
export function resolveThemeRuntime(
  config: ThemeConfig | null | undefined,
  options?: ResolveThemeOptions,
): ThemeRuntime {
  const vars = resolveThemeCssVars(config, options)
  const attrs = resolveThemeDataAttributes(config, options)
  const dataAttributes: ThemeRuntime["dataAttributes"] = {}

  if (attrs.cardStyle) dataAttributes["data-card-style"] = attrs.cardStyle
  if (attrs.buttonStyle) dataAttributes["data-button-style"] = attrs.buttonStyle
  if (attrs.density) dataAttributes["data-density"] = attrs.density
  if (attrs.portalShell) dataAttributes["data-portal-shell"] = attrs.portalShell
  if (attrs.badgeStyle) dataAttributes["data-badge-style"] = attrs.badgeStyle
  if (attrs.checkoutWatermarkVisible === false) {
    dataAttributes["data-checkout-watermark"] = "hidden"
  }
  if (attrs.uppercaseEyebrows) {
    dataAttributes["data-uppercase-eyebrows"] = "true"
  }
  if (PALETTE_SIGNAL_VARS.some((key) => key in vars)) {
    dataAttributes["data-theme-palette"] = "custom"
  }
  if (vars["--theme-heading-weight"]) {
    dataAttributes["data-heading-weight"] = ""
  }
  if (vars["--theme-heading-tracking"]) {
    dataAttributes["data-heading-tracking"] = ""
  }
  if (vars["--theme-font-heading-scale"]) {
    dataAttributes["data-heading-scale"] = ""
  }

  return {
    vars,
    attrs,
    dataAttributes,
    // Dark only when the theme actually paints a palette: a typography-only
    // theme must not flip the EdgeOS defaults to their dark variant.
    isDark: attrs.mode === "dark" && "--background" in vars,
    googleFontsUrl: buildGoogleFontsUrl(
      extractThemeFontFamilies(config, options),
    ),
  }
}

let tenantThemeMutes = 0
/** The tenant tag's own `media`, kept while it is muted (`null` = none). */
let mutedTenantThemeMedia: string | null | undefined

/**
 * Turns off the server-rendered tenant theme `<style>` until the returned
 * function is called. A live preview carries the whole effective theme, so
 * the published tenant tokens underneath it must not show through where the
 * preview resets or clears a token. Reference counted: the tag comes back
 * only when the last caller releases it.
 */
export function muteTenantThemeStyle(): () => void {
  tenantThemeMutes += 1
  if (tenantThemeMutes === 1) {
    const tag = document.getElementById(TENANT_THEME_ELEMENT_ID)
    if (tag) {
      mutedTenantThemeMedia = tag.getAttribute("media")
      tag.setAttribute("media", "not all")
    }
  }
  let released = false
  return () => {
    if (released) return
    released = true
    tenantThemeMutes -= 1
    if (tenantThemeMutes > 0 || mutedTenantThemeMedia === undefined) return
    const tag = document.getElementById(TENANT_THEME_ELEMENT_ID)
    if (tag) {
      if (mutedTenantThemeMedia === null) tag.removeAttribute("media")
      else tag.setAttribute("media", mutedTenantThemeMedia)
    }
    mutedTenantThemeMedia = undefined
  }
}

/**
 * The SSR `<style>` body for a theme: custom properties on `:root`, plus the
 * body font and base size, which have to be real properties to win over the
 * `next/font` class on <body>.
 *
 * Doubled `:root:root` so the tenant palette outranks the `.dark` defaults in
 * globals.css regardless of stylesheet order. Every value has passed through
 * `themeCssVarsToStyleString`, which drops keys and values that could break
 * out of the declaration block.
 */
export function buildThemeStyleSheet(vars: Record<string, string>): string {
  const ssrVars = { ...vars }
  if (vars["--theme-font-family"]) {
    ssrVars["--font-sans"] = vars["--theme-font-family"]
  }
  const root = themeCssVarsToStyleString(ssrVars, ":root:root")
  if (!root) return ""
  const rules = [root]
  if (vars["--theme-font-family"]) {
    rules.push(":root body{font-family:var(--theme-font-family)}")
  }
  if (vars["--theme-font-base-size"]) {
    rules.push(":root:root{font-size:var(--theme-font-base-size)}")
  }
  return rules.join("")
}
