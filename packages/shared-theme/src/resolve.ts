import { pickReadableForeground } from "./contrast"
import { toCssFontFamily } from "./google-font"
import { expandThemeLayer } from "./merge"
import type {
  BadgeStyle,
  ButtonStyle,
  CardStyle,
  ContentWidth,
  HeadingTracking,
  PortalShellLayout,
  ThemeColors,
  ThemeConfig,
  ThemeDensity,
  ThemeMode,
} from "./schema"

const LIGHT_DEFAULTS = {
  background: "oklch(1 0 0)",
  foreground: "oklch(0.145 0 0)",
  card: "oklch(1 0 0)",
  muted: "oklch(0.965 0.005 285)",
  mutedForeground: "oklch(0.556 0.01 260)",
  border: "oklch(0.922 0.005 285)",
  sidebar: "oklch(0.985 0 0)",
  sidebarForeground: "oklch(0.37 0.01 260)",
  success: "#15803d",
  successForeground: "#ffffff",
  successMuted: "#f0fdf4",
  warning: "#b45309",
  warningForeground: "#ffffff",
  warningMuted: "#fffbeb",
  info: "#1d4ed8",
  infoForeground: "#ffffff",
  infoMuted: "#eff6ff",
}

const DARK_DEFAULTS = {
  background: "oklch(0.145 0 0)",
  foreground: "oklch(0.985 0 0)",
  card: "oklch(0.205 0.015 285)",
  muted: "oklch(0.26 0.005 285)",
  mutedForeground: "oklch(0.7 0.02 260)",
  border: "oklch(0.3 0.005 285)",
  sidebar: "oklch(0.18 0.015 260)",
  sidebarForeground: "oklch(0.965 0.005 260)",
  success: "#22c55e",
  successForeground: "#052e16",
  successMuted: "#052e16",
  warning: "#f59e0b",
  warningForeground: "#1c1917",
  warningMuted: "#451a03",
  info: "#60a5fa",
  infoForeground: "#0f172a",
  infoMuted: "#172554",
}

const TRACKING_MAP: Record<HeadingTracking, string> = {
  tight: "-0.025em",
  normal: "0em",
  wide: "0.03em",
}

const CONTENT_WIDTH_MAP: Record<ContentWidth, string> = {
  focused: "48rem",
  standard: "64rem",
  wide: "80rem",
}

const mix = (a: string, b: string, pctA: number): string =>
  `color-mix(in oklab, ${a} ${pctA}%, ${b} ${100 - pctA}%)`

function computeColorVars(colors: ThemeColors | undefined): Record<string, string> {
  if (!colors) return {}

  const vars: Record<string, string> = {}

  // Per-surface checkout overrides apply even without mode/primary
  if (colors.checkout_navbar_bg) {
    vars["--checkout-navbar-bg"] = colors.checkout_navbar_bg
    vars["--checkout-nav-bg"] = colors.checkout_navbar_bg
  }
  if (colors.checkout_subtitle_color) {
    vars["--checkout-subtitle"] = colors.checkout_subtitle_color
  }
  if (colors.checkout_bottom_bar_bg_color) {
    vars["--checkout-bottom-bar-bg"] = colors.checkout_bottom_bar_bg_color
  }
  if (colors.checkout_bottom_bar_text_color) {
    vars["--checkout-bottom-bar-text"] = colors.checkout_bottom_bar_text_color
  }
  if (colors.checkout_nav_text_color) {
    vars["--checkout-badge-title"] = colors.checkout_nav_text_color
    vars["--checkout-nav-text"] = colors.checkout_nav_text_color
    vars["--checkout-badge-title-disabled"] =
      `color-mix(in srgb, ${colors.checkout_nav_text_color} 70%, transparent)`
  }
  if (colors.checkout_nav_monochrome_emoji) {
    vars["--checkout-nav-emoji-filter"] =
      typeof colors.checkout_nav_monochrome_emoji === "string"
        ? colors.checkout_nav_monochrome_emoji
        : "brightness(0) saturate(0) invert(1)"
  }
  if (colors.card_background_color) {
    vars["--step-card-bg"] = colors.card_background_color
  }
  if (colors.card_foreground_color) {
    vars["--step-card-fg"] = colors.card_foreground_color
  }
  if (colors.checkout_watermark_color) {
    vars["--checkout-watermark"] = colors.checkout_watermark_color
  }
  if (colors.input_color) {
    vars["--input"] = colors.input_color
  }
  if (colors.secondary_color) {
    vars["--secondary"] = colors.secondary_color
    vars["--secondary-foreground"] = pickReadableForeground(
      colors.secondary_color,
    )
  }
  if (colors.accent_color) {
    vars["--accent"] = colors.accent_color
    vars["--accent-foreground"] = pickReadableForeground(colors.accent_color)
  }

  const hasPaletteSignal = Boolean(
    colors.mode ||
      colors.primary_color ||
      colors.background_color ||
      colors.foreground_color ||
      colors.surface_color ||
      colors.sidebar_background_color ||
      colors.border_color,
  )

  if (!hasPaletteSignal) return vars

  const mode: ThemeMode = colors.mode === "dark" ? "dark" : "light"
  const palette = mode === "dark" ? DARK_DEFAULTS : LIGHT_DEFAULTS
  const primary = colors.primary_color
  const tintPct =
    typeof colors.surface_tint_intensity === "number" && primary
      ? Math.max(0, Math.min(100, colors.surface_tint_intensity))
      : 0

  // Subtle brand tinting of neutral surfaces (scaled to 0..10% so surfaces stay clean)
  const bgTint = Math.round(tintPct * 0.08)
  const sidebarTint = Math.round(tintPct * 0.12)

  const baseBackground = colors.background_color || palette.background
  const background =
    !colors.background_color && bgTint > 0 && primary
      ? mix(primary, baseBackground, bgTint)
      : baseBackground

  const foreground =
    colors.foreground_color ||
    (colors.background_color
      ? pickReadableForeground(colors.background_color, "#f8fafc", "#0f172a")
      : palette.foreground)

  const card = colors.surface_color || colors.card_background_color || palette.card
  const cardForeground =
    colors.surface_foreground_color ||
    colors.card_foreground_color ||
    (colors.surface_color
      ? pickReadableForeground(colors.surface_color, "#f8fafc", "#0f172a")
      : foreground)

  const baseSidebar = colors.sidebar_background_color || palette.sidebar
  const sidebar =
    !colors.sidebar_background_color && sidebarTint > 0 && primary
      ? mix(primary, baseSidebar, sidebarTint)
      : baseSidebar

  const sidebarForeground =
    colors.sidebar_foreground_color ||
    (colors.sidebar_background_color
      ? pickReadableForeground(
          colors.sidebar_background_color,
          "#f8fafc",
          "#0f172a",
        )
      : palette.sidebarForeground)

  const muted =
    colors.muted_color ||
    (colors.background_color
      ? mix(foreground, background, mode === "dark" ? 12 : 6)
      : palette.muted)
  const mutedForeground =
    colors.muted_foreground_color ||
    (colors.background_color
      ? mix(foreground, background, 62)
      : palette.mutedForeground)
  const border =
    colors.border_color ||
    (colors.background_color
      ? mix(foreground, background, mode === "dark" ? 18 : 12)
      : palette.border)
  const sidebarBorder = colors.border_color || mix(sidebarForeground, sidebar, 14)

  Object.assign(vars, {
    "--background": background,
    "--foreground": foreground,
    "--card": card,
    "--card-foreground": cardForeground,
    "--popover": card,
    "--popover-foreground": cardForeground,
    "--muted": muted,
    "--muted-foreground": mutedForeground,
    "--border": border,
    "--input": colors.input_color || border,

    // Portal semantic tokens
    "--heading": foreground,
    "--heading-secondary": mutedForeground,
    "--body": foreground,
    "--pass-title": foreground,
    "--pass-text": mutedForeground,
    "--nav-text": sidebarForeground,
    "--nav-text-secondary": mix(sidebarForeground, sidebar, 65),

    // Status semantic tokens (adapt automatically to light/dark)
    "--success": palette.success,
    "--success-foreground": palette.successForeground,
    "--success-muted": palette.successMuted,
    "--warning": palette.warning,
    "--warning-foreground": palette.warningForeground,
    "--warning-muted": palette.warningMuted,
    "--info": palette.info,
    "--info-foreground": palette.infoForeground,
    "--info-muted": palette.infoMuted,

    // Sidebar tokens
    "--sidebar": sidebar,
    "--sidebar-foreground": sidebarForeground,
    "--sidebar-accent": mix(sidebar, sidebarForeground, 88),
    "--sidebar-accent-foreground": sidebarForeground,
    "--sidebar-border": sidebarBorder,

    // Checkout neutrals
    "--checkout-title": foreground,
    "--checkout-subtitle": colors.checkout_subtitle_color || mutedForeground,
    "--checkout-watermark":
      colors.checkout_watermark_color || mix(background, foreground, 95),
    "--checkout-navbar-bg":
      colors.checkout_navbar_bg || mix(background, "transparent", 85),
    "--checkout-nav-bg":
      colors.checkout_navbar_bg || mix(background, "transparent", 85),
    "--checkout-footer-bg": mix(background, "transparent", 85),
    "--checkout-card-bg": card,
  })

  if (primary) {
    const primaryFg =
      colors.primary_foreground_color || pickReadableForeground(primary)
    const secondary = colors.secondary_color || muted
    const hasSecondaryBrand = Boolean(colors.secondary_color)
    const secondaryFg = hasSecondaryBrand
      ? pickReadableForeground(secondary)
      : foreground
    const accent = colors.accent_color || mix(card, primary, 90)
    const accentFg = colors.accent_color
      ? pickReadableForeground(colors.accent_color)
      : foreground

    vars["--primary"] = primary
    vars["--primary-foreground"] = primaryFg
    vars["--secondary"] = secondary
    vars["--secondary-foreground"] = secondaryFg
    vars["--accent"] = accent
    vars["--accent-foreground"] = accentFg
    vars["--ring"] = primary
    vars["--sidebar-primary"] = primary
    vars["--sidebar-primary-foreground"] = primaryFg
    vars["--sidebar-ring"] = primary
    vars["--checkout-badge-bg"] = primary
    vars["--checkout-badge-title"] = colors.checkout_nav_text_color || primaryFg
    vars["--checkout-nav-text"] = colors.checkout_nav_text_color || primaryFg
    vars["--checkout-button"] = primary
    vars["--checkout-button-title"] = primaryFg
  }

  return vars
}

export interface ResolveThemeOptions {
  /**
   * Set true when `rawConfig` was already produced by `mergeThemeConfigs(...)`
   * so declared presets are not expanded a second time (which would resurrect
   * tokens suppressed with explicit `null` in a child layer).
   */
  alreadyExpanded?: boolean
}

/**
 * Resolves a ThemeConfig (expanding any declared preset unless
 * `options.alreadyExpanded` is true) into CSS custom properties suitable for
 * SSR `<style>:root{...}</style>` or inline styles.
 */
export function resolveThemeCssVars(
  rawConfig: ThemeConfig | null | undefined,
  options?: ResolveThemeOptions,
): Record<string, string> {
  if (!rawConfig) return {}
  const config = options?.alreadyExpanded ? rawConfig : expandThemeLayer(rawConfig)
  const styles: Record<string, string> = { ...computeColorVars(config.colors) }

  // Typography
  if (config.typography?.font_base_size) {
    styles["--theme-font-base-size"] = config.typography.font_base_size
  }
  if (
    typeof config.typography?.font_heading_scale === "number" &&
    config.typography.font_heading_scale >= 1 &&
    config.typography.font_heading_scale <= 3
  ) {
    styles["--theme-font-heading-scale"] = String(
      config.typography.font_heading_scale,
    )
  }
  if (config.typography?.heading_weight) {
    styles["--theme-heading-weight"] = String(config.typography.heading_weight)
  }
  if (config.typography?.heading_tracking) {
    styles["--theme-heading-tracking"] =
      TRACKING_MAP[config.typography.heading_tracking] ?? "0em"
  }
  if (config.typography?.font_family) {
    const css = toCssFontFamily(config.typography.font_family)
    if (css) styles["--theme-font-family"] = css
  }
  if (config.typography?.font_heading_family) {
    const css = toCssFontFamily(config.typography.font_heading_family)
    if (css) styles["--theme-font-heading-family"] = css
  }
  if (config.typography?.font_mono_family) {
    const css = toCssFontFamily(config.typography.font_mono_family, "monospace")
    if (css) styles["--theme-font-mono-family"] = css
  }

  // Shape & radius (shape.* takes precedence over legacy v1 top-level keys)
  const radius = config.shape?.radius ?? config.radius
  const borderRadius = config.shape?.border_radius ?? config.border_radius
  if (radius) {
    styles["--radius"] = radius
  }
  if (borderRadius) {
    styles["--border-radius"] = borderRadius
  }

  // Content max-width
  if (config.layout?.content_width) {
    styles["--portal-content-max-width"] =
      CONTENT_WIDTH_MAP[config.layout.content_width]
  }

  return styles
}

export interface ThemeDataAttributes {
  mode: ThemeMode
  cardStyle?: CardStyle
  buttonStyle?: ButtonStyle
  badgeStyle?: BadgeStyle
  density?: ThemeDensity
  portalShell?: PortalShellLayout
  uppercaseEyebrows?: boolean
  checkoutWatermarkVisible?: boolean
}

export function resolveThemeDataAttributes(
  rawConfig: ThemeConfig | null | undefined,
  options?: ResolveThemeOptions,
): ThemeDataAttributes {
  const config = options?.alreadyExpanded
    ? (rawConfig ?? {})
    : expandThemeLayer(rawConfig)
  return {
    mode: config.colors?.mode === "dark" ? "dark" : "light",
    cardStyle: config.shape?.card_style,
    buttonStyle: config.shape?.button_style,
    badgeStyle: config.shape?.badge_style,
    density: config.shape?.density,
    portalShell: config.layout?.portal_shell,
    uppercaseEyebrows: config.typography?.uppercase_eyebrows,
    checkoutWatermarkVisible: config.checkout_watermark_visible,
  }
}

export function extractThemeFontFamilies(
  rawConfig: ThemeConfig | null | undefined,
  options?: ResolveThemeOptions,
): string[] {
  const config = options?.alreadyExpanded
    ? (rawConfig ?? {})
    : expandThemeLayer(rawConfig)
  const families: string[] = []
  if (config.typography?.font_family) {
    families.push(config.typography.font_family)
  }
  if (config.typography?.font_heading_family) {
    families.push(config.typography.font_heading_family)
  }
  if (config.typography?.font_mono_family) {
    families.push(config.typography.font_mono_family)
  }
  return families
}

const SAFE_CSS_PROP = /^--[a-z0-9-]+$/
const SAFE_CSS_VALUE = /^[^;{}<>\\]+$/

/**
 * Serializes resolved CSS custom properties into a safe `:root{...}` block
 * for SSR `<style>` injection without FOUC.
 */
export function themeCssVarsToStyleString(
  vars: Record<string, string>,
  selector = ":root",
): string {
  const entries = Object.entries(vars).filter(
    ([prop, value]) => SAFE_CSS_PROP.test(prop) && SAFE_CSS_VALUE.test(value),
  )
  if (entries.length === 0) return ""
  const declarations = entries
    .map(([prop, value]) => `${prop}:${value}`)
    .join(";")
  return `${selector}{${declarations}}`
}
