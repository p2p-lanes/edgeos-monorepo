"use client"

import {
  buildCustomCssStyleSheet,
  mergeOntoResolvedTheme,
  mergeThemeConfigs,
  type ThemeConfig,
} from "@edgeos/shared-theme"
import {
  type CSSProperties,
  createContext,
  type ReactNode,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useSyncExternalStore,
} from "react"
import { type CustomCssHandle, claimCustomCss } from "@/lib/custom-css"
import {
  getThemePreviewServerSnapshot,
  getThemePreviewSnapshot,
  subscribeThemePreview,
} from "@/lib/theme-preview"
import {
  getTenantThemeConfig,
  muteTenantThemeStyle,
  resolveThemeRuntime,
  THEME_DATA_ATTRIBUTE_NAMES,
} from "@/lib/theme-runtime"
import { CityContext } from "./cityProvider"
import { useOptionalTenant } from "./tenantProvider"

export type { ThemeConfig } from "@edgeos/shared-theme"

// ─────────────────────────────────────────────────────────────────────────────
// Layered theme system, powered by `@edgeos/shared-theme`.
//
// Themes stack from lowest to highest precedence:
//   tenant (organization) → popup (gathering) → sales flow
//
// A live preview from the Theme Studio is not another layer: the studio sends
// the whole effective theme it is editing, so it replaces the stack. That way
// a token the admin resets or clears disappears from the preview instead of
// falling back to the published value underneath.
//
// The document scope (portal, public pages) paints tenant + gathering onto
// <html>, so Radix portals (dropdowns, dialogs) inherit it. The local scope
// (a sales flow's checkout) paints the full stack onto its own wrapper, so the
// flow's look never leaks into the surrounding portal chrome.
// ─────────────────────────────────────────────────────────────────────────────

const ThemeScopeContext = createContext<CSSProperties | undefined>(undefined)
const ResolvedThemeContext = createContext<ThemeConfig | null>(null)

const EMPTY_THEME: ThemeConfig = Object.freeze({}) as ThemeConfig

export function useThemeScopeStyle() {
  return useContext(ThemeScopeContext)
}

/**
 * The merged, preset-expanded theme in effect for this subtree: colours,
 * typography, `shape`, `backgrounds`, `layout` and `branding`. Empty outside
 * a ThemeProvider.
 */
export function useResolvedTheme(): ThemeConfig {
  return useContext(ResolvedThemeContext) ?? EMPTY_THEME
}

function useLivePreviewTheme(): ThemeConfig | null {
  return useSyncExternalStore(
    subscribeThemePreview,
    getThemePreviewSnapshot,
    getThemePreviewServerSnapshot,
  )
}

export default function ThemeProvider({
  children,
  config,
  scope = "document",
  resolved = false,
}: {
  children: ReactNode
  /**
   * Theme layered on top of the tenant's.
   *
   * In the local scope this is the sales flow's theme, stacked on the tenant
   * and gathering themes (unless `resolved` is true, meaning the backend
   * already merged tenant -> popup -> flow). In the document scope it stands
   * in for the gathering's own theme (pages with no CityProvider pass it
   * explicitly).
   */
  config?: ThemeConfig | null
  /** Applies flow tokens to the checkout subtree instead of the document. */
  scope?: "document" | "local"
  /**
   * When true, `config` is already a server-resolved effective theme (e.g.
   * checkout runtime), so parent layers are not re-applied underneath it.
   */
  resolved?: boolean
}) {
  // The raw contexts, not `useCityProvider`/`useTenant`, which throw when
  // their provider is missing. The checkout mounts this provider with an
  // explicit `config` and has no CityProvider of its own.
  const cityContext = useContext(CityContext)
  const tenantContext = useOptionalTenant()
  const popupTheme = cityContext?.getCity()?.theme_config as
    | ThemeConfig
    | null
    | undefined
  const tenantTheme = getTenantThemeConfig(tenantContext?.tenant)
  const livePreview = useLivePreviewTheme()

  const mergedTheme = useMemo(
    () =>
      // A live preview and a `resolved` config are already merged themes:
      // re-expanding their preset would undo `null` suppressions.
      livePreview
        ? mergeOntoResolvedTheme(livePreview)
        : resolved
          ? mergeOntoResolvedTheme(config)
          : scope === "local"
            ? mergeThemeConfigs(tenantTheme, popupTheme, config)
            : mergeThemeConfigs(
                tenantTheme,
                config !== undefined ? config : popupTheme,
              ),
    [resolved, scope, tenantTheme, popupTheme, config, livePreview],
  )

  // `mergeThemeConfigs` already expanded every preset; expanding again would
  // bring back tokens a layer suppressed with `null`.
  const runtime = useMemo(
    () => resolveThemeRuntime(mergedTheme, { alreadyExpanded: true }),
    [mergedTheme],
  )
  const themeStyles = runtime.vars
  const { dataAttributes, isDark, googleFontsUrl } = runtime

  // Apply the overrides to <html> so Radix Portals (dropdowns, popovers,
  // tooltips, dialogs) inherit the CSS variables — they render outside of
  // the React tree via document.body, so wrapping <div style> doesn't reach
  // them. Cleanup restores whatever was there before (the SSR tenant theme
  // lives in a <style> tag and data attributes the root layout rendered).
  useEffect(() => {
    if (scope !== "document") return

    const root = document.documentElement
    const keys = Object.keys(themeStyles)
    const previous: Record<string, string> = {}
    for (const key of keys) {
      previous[key] = root.style.getPropertyValue(key)
      root.style.setProperty(key, themeStyles[key])
    }

    const previousAttributes = THEME_DATA_ATTRIBUTE_NAMES.map(
      (name) => [name, root.getAttribute(name)] as const,
    )
    for (const name of THEME_DATA_ATTRIBUTE_NAMES) {
      const value = dataAttributes[name]
      if (value === undefined) root.removeAttribute(name)
      else root.setAttribute(name, value)
    }
    const previousDark = root.classList.contains("dark")
    root.classList.toggle("dark", isDark)

    // Base font size is a regular CSS property, not a custom prop.
    const fontSize = themeStyles["--theme-font-base-size"]
    const previousFontSize = fontSize ? root.style.fontSize : ""
    if (fontSize) root.style.fontSize = fontSize

    // The body font has to be set as a real `font-family` on <body>, not just
    // via `--font-sans`: layout.tsx puts `GeistSans.className` on <body>, and
    // that class declares font-family directly, so it beats the Tailwind
    // variable. `--font-sans` is set too, for elements that opt in with an
    // explicit `font-sans` utility.
    //
    // Checkout skins are unaffected: they declare font-family on their own
    // wrapper (`.checkout-amanita`), and a rule that matches an element always
    // beats a value inherited from <body>. Do not make this `!important`.
    const body = document.body
    const bodyFont = themeStyles["--theme-font-family"]
    const previousBodyFont = bodyFont ? body.style.fontFamily : ""
    const previousFontSans = bodyFont
      ? root.style.getPropertyValue("--font-sans")
      : ""
    if (bodyFont) {
      body.style.fontFamily = bodyFont
      root.style.setProperty("--font-sans", bodyFont)
    }

    return () => {
      for (const key of keys) {
        if (previous[key]) root.style.setProperty(key, previous[key])
        else root.style.removeProperty(key)
      }
      for (const [name, value] of previousAttributes) {
        if (value === null) root.removeAttribute(name)
        else root.setAttribute(name, value)
      }
      root.classList.toggle("dark", previousDark)
      if (fontSize) root.style.fontSize = previousFontSize
      if (bodyFont) {
        body.style.fontFamily = previousBodyFont
        if (previousFontSans) {
          root.style.setProperty("--font-sans", previousFontSans)
        } else {
          root.style.removeProperty("--font-sans")
        }
      }
    }
  }, [scope, themeStyles, dataAttributes, isDark])

  // The SSR tenant theme <style> sits under the inline vars above, so any
  // token the preview leaves out would fall back to the published tenant
  // value. While a preview is live, turn that tag off; it comes back when the
  // preview ends.
  const previewActive = livePreview !== null
  useEffect(() => {
    if (scope !== "document" || !previewActive) return
    return muteTenantThemeStyle()
  }, [scope, previewActive])

  // Load the picked families from Google. The root layout already ships the
  // tenant's fonts in the SSR <head>; this covers gathering, flow and preview
  // fonts, and skips a stylesheet that is already on the page.
  useEffect(() => {
    if (!googleFontsUrl) return

    const alreadyLoaded = Array.from(
      document.head.querySelectorAll<HTMLLinkElement>('link[rel="stylesheet"]'),
    ).some((link) => link.getAttribute("href") === googleFontsUrl)
    if (alreadyLoaded) return

    // Preconnect to the font CDN as well as the stylesheet host: the CSS and
    // the woff2 files come from different origins.
    const preconnects = [
      "https://fonts.googleapis.com",
      "https://fonts.gstatic.com",
    ].map((origin) => {
      const link = document.createElement("link")
      link.rel = "preconnect"
      link.href = origin
      if (origin.includes("gstatic")) link.crossOrigin = "anonymous"
      document.head.appendChild(link)
      return link
    })

    const stylesheet = document.createElement("link")
    stylesheet.rel = "stylesheet"
    stylesheet.href = googleFontsUrl
    document.head.appendChild(stylesheet)

    return () => {
      stylesheet.remove()
      for (const link of preconnects) link.remove()
    }
  }, [googleFontsUrl])

  // Sanitized Custom CSS for the merged stack (tenant → gathering → flow, or
  // the live preview). `custom_css_enabled: false` is the kill-switch.
  const customCss = useMemo(
    () =>
      buildCustomCssStyleSheet(
        mergedTheme.custom_css,
        mergedTheme.custom_css_enabled !== false,
      ),
    [mergedTheme.custom_css, mergedTheme.custom_css_enabled],
  )

  // Exactly one Custom CSS stylesheet is active (see `claimCustomCss`). The
  // merged stack supersedes the tenant-only CSS the root layout rendered on
  // the server (a gathering may replace it, a preview may turn it off); a
  // local scope (checkout), whose stack also includes the tenant and
  // gathering layers, renders its own <style> and outranks the document.
  const customCssClaimRef = useRef<CustomCssHandle | null>(null)
  // Latest CSS for the claim effect, which only re-runs on a scope change:
  // claiming with it (not "") keeps the Custom CSS on screen across the swap.
  const customCssRef = useRef(customCss)
  useEffect(() => {
    const local = scope === "local"
    const handle = claimCustomCss({
      priority: local ? 1 : 0,
      css: customCssRef.current,
      inline: local,
    })
    customCssClaimRef.current = handle
    return () => {
      handle.release()
      customCssClaimRef.current = null
    }
  }, [scope])
  useEffect(() => {
    customCssRef.current = customCss
    customCssClaimRef.current?.update(customCss)
  }, [customCss])

  const fontSize = themeStyles["--theme-font-base-size"]
  const bodyFont = themeStyles["--theme-font-family"]
  const localStyles = useMemo<CSSProperties>(
    () =>
      ({
        ...themeStyles,
        ...(fontSize ? { fontSize } : {}),
        // `font-family` (not just the variable) so the checkout subtree
        // overrides the GeistSans class on <body>, and `--font-sans` for
        // elements inside it that opt in with the `font-sans` utility.
        ...(bodyFont ? { fontFamily: bodyFont, "--font-sans": bodyFont } : {}),
      }) as CSSProperties,
    [themeStyles, fontSize, bodyFont],
  )

  if (scope === "local") {
    return (
      <ResolvedThemeContext.Provider value={mergedTheme}>
        <ThemeScopeContext.Provider value={localStyles}>
          <div
            className={isDark ? "dark text-foreground" : "text-foreground"}
            style={localStyles}
            data-theme-scope="local"
            {...dataAttributes}
          >
            {customCss && (
              <style
                // Sanitized by buildCustomCssStyleSheet.
                // biome-ignore lint/security/noDangerouslySetInnerHtml: sanitized custom CSS
                dangerouslySetInnerHTML={{ __html: customCss }}
              />
            )}
            {children}
          </div>
        </ThemeScopeContext.Provider>
      </ResolvedThemeContext.Provider>
    )
  }

  return (
    <ResolvedThemeContext.Provider value={mergedTheme}>
      <ThemeScopeContext.Provider value={undefined}>
        {children}
      </ThemeScopeContext.Provider>
    </ResolvedThemeContext.Provider>
  )
}
