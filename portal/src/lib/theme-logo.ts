import {
  isSafeMediaUrl,
  parseColorToRgb,
  pickReadableForeground,
  type ThemeConfig,
} from "@edgeos/shared-theme"

function usableUrl(url: string | null | undefined): string | null {
  const trimmed = url?.trim()
  return trimmed && isSafeMediaUrl(trimmed) ? trimmed : null
}

/**
 * The logo to show for the active theme: the theme's own branding logo for
 * its colour mode (`branding.logo_dark_url` on dark themes,
 * `branding.logo_light_url` otherwise), then the other mode's logo, then the
 * organization's `logo_url`. Unsafe URLs (anything but http(s) or a
 * site-relative path) are skipped.
 */
export function resolveThemeLogoUrl(
  theme: ThemeConfig | null | undefined,
  tenantLogoUrl?: string | null,
  options: { darkSurface?: boolean } = {},
): string | null {
  const branding = theme?.branding
  const light = usableUrl(branding?.logo_light_url)
  const dark = usableUrl(branding?.logo_dark_url)
  const darkSurface = options.darkSurface ?? theme?.colors?.mode === "dark"
  const themeLogo = darkSurface ? (dark ?? light) : (light ?? dark)
  return themeLogo ?? usableUrl(tenantLogoUrl)
}

/**
 * Whether the theme's sidebar (and top nav) paints a dark surface. An explicit
 * `sidebar_background_color` decides on its own, so a light theme with a dark
 * sidebar counts as dark; otherwise the sidebar follows the colour mode.
 */
export function isSidebarSurfaceDark(
  theme: ThemeConfig | null | undefined,
): boolean {
  const sidebar = theme?.colors?.sidebar_background_color?.trim()
  if (sidebar && parseColorToRgb(sidebar)) {
    return pickReadableForeground(sidebar) === "#ffffff"
  }
  return theme?.colors?.mode === "dark"
}
