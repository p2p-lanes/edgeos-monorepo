import { buildCustomCssStyleSheet } from "@edgeos/shared-theme"
import { GeistSans } from "geist/font/sans"
import type { Metadata, Viewport } from "next"
import localFont from "next/font/local"
import { headers } from "next/headers"
import "./globals.css"
import { Suspense } from "react"
import { Toaster } from "sonner"
import { MetaPixel } from "@/components/MetaPixel"
import { PortalAttribution } from "@/components/PortalAttribution"
import GoogleAnalytics from "@/components/utils/GoogleAnalytics"
import { TENANT_CUSTOM_CSS_ELEMENT_ID } from "@/lib/custom-css"
import { buildShareMetadata } from "@/lib/share-metadata"
import {
  getMetadataBase,
  resolveRequestTenant,
  resolveTenantForMetadata,
} from "@/lib/tenant-metadata"
import { PREVIEW_ORIGINS_META_NAME } from "@/lib/theme-preview"
import {
  buildThemeStyleSheet,
  getTenantThemeConfig,
  resolveThemeRuntime,
  TENANT_THEME_ELEMENT_ID,
} from "@/lib/theme-runtime"
import QueryProvider from "@/providers/queryProvider"
import { TenantProvider } from "@/providers/tenantProvider"

// Same face and options as `geist/font/mono`, minus the preload: the mono font
// only dresses small text (codes, IDs), so preloading its 70 KB on every page
// competed with the critical path for nothing. It now downloads the first
// time something on screen uses it.
const GeistMono = localFont({
  src: "../../node_modules/geist/dist/fonts/geist-mono/GeistMono-Variable.woff2",
  variable: "--font-geist-mono",
  adjustFontFallback: false,
  fallback: [
    "ui-monospace",
    "SFMono-Regular",
    "Roboto Mono",
    "Menlo",
    "Monaco",
    "Liberation Mono",
    "DejaVu Sans Mono",
    "Courier New",
    "monospace",
  ],
  weight: "100 900",
  preload: false,
})

const FALLBACK_NAME = "Edge Portal"
const FALLBACK_DESCRIPTION =
  "Welcome to the Edge Portal. Log in or sign up to access events."

export async function generateMetadata(): Promise<Metadata> {
  const tenant = await resolveTenantForMetadata()
  const metadataBase = await getMetadataBase()

  const name = tenant?.name ? `${tenant.name} Portal` : FALLBACK_NAME
  const description = tenant?.name
    ? `Welcome to the ${tenant.name} Portal. Log in or sign up to access ${tenant.name} events.`
    : FALLBACK_DESCRIPTION

  return {
    metadataBase,
    ...buildShareMetadata({
      title: name,
      description,
      imageUrl: tenant?.image_url,
      imageAlt: name,
    }),
    icons: {
      icon: tenant?.icon_url ?? "/icons/icon.png",
      apple: tenant?.icon_url ?? "/icons/icon-192.png",
    },
  }
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
  userScalable: false,
  themeColor: "#ffffff",
}

/**
 * Origin of the backend API, derived from the runtime env — never
 * hardcoded. Returns null when the env var is missing or malformed so the
 * preconnect hint is simply skipped instead of pointing somewhere wrong.
 */
function getApiOrigin(): string | null {
  try {
    return new URL(process.env.NEXT_PUBLIC_API_URL ?? "").origin
  } catch {
    return null
  }
}

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  // The portal is client-rendered: every page pays DNS + TCP + TLS to the
  // API after hydration, in the critical path (tenant + checkout runtime
  // fetches). Preconnecting from the initial HTML moves those handshakes
  // off the critical path. Rendered as a <link> element (hoisted to <head>
  // by React) because react-dom's preconnect() is a no-op in Server
  // Components. `crossOrigin` matches the CORS mode of the SDK fetches so
  // the warmed connection is actually reused.
  const apiOrigin = getApiOrigin()

  // Resolved on the server (cached, shared with generateMetadata) so the
  // TenantProvider can render its children as soon as the page hydrates,
  // instead of keeping a full-screen loader while the browser fetches the
  // same tenant.
  const initialTenant = await resolveRequestTenant()

  const headersList = await headers()
  const isCustomDomain = headersList.get("x-custom-domain") === "true"
  const middlewareTenantId = isCustomDomain
    ? (headersList.get("x-tenant-id") ?? null)
    : null
  const middlewareTenantSlug = isCustomDomain
    ? (headersList.get("x-tenant-slug") ?? null)
    : null
  const middlewareLandingMode = isCustomDomain
    ? ((headersList.get("x-landing-mode") as "portal" | "checkout" | null) ??
      null)
    : null
  const middlewareActivePopupSlug = isCustomDomain
    ? (headersList.get("x-active-popup-slug") ?? null)
    : null

  // The tenant's theme is painted from the server so every page — login,
  // coming soon, popup picker — is branded on first paint instead of flashing
  // the EdgeOS defaults until ThemeProvider hydrates. ThemeProvider then
  // layers the gathering on top on the client (a live preview replaces the
  // whole stack and mutes this tag).
  const tenantThemeConfig = getTenantThemeConfig(initialTenant)
  const tenantTheme = resolveThemeRuntime(tenantThemeConfig)
  const tenantThemeCss = buildThemeStyleSheet(tenantTheme.vars)
  // The organization's Custom CSS, sanitized, so overrides keyed on the
  // `data-edgeos-part` hooks apply on first paint too. ThemeProvider takes
  // over on the client (gathering CSS, live preview, kill-switch).
  const tenantCustomCss = buildCustomCssStyleSheet(
    tenantThemeConfig?.custom_css,
    tenantThemeConfig?.custom_css_enabled !== false,
  )

  // Read at request time, so the backoffice that may drive the Theme Studio
  // preview is configured per environment without rebuilding the image.
  const backofficeOrigins = process.env.BACKOFFICE_URL?.trim()

  return (
    <html
      lang="en"
      suppressHydrationWarning
      className={tenantTheme.isDark ? "dark" : undefined}
      {...tenantTheme.dataAttributes}
    >
      <head>
        {backofficeOrigins && (
          <meta name={PREVIEW_ORIGINS_META_NAME} content={backofficeOrigins} />
        )}
        {tenantThemeCss && (
          <style
            id={TENANT_THEME_ELEMENT_ID}
            // Built by themeCssVarsToStyleString, which keeps only
            // `--[a-z0-9-]+` keys and values free of `;{}<>\\`.
            // biome-ignore lint/security/noDangerouslySetInnerHtml: sanitized CSS custom properties
            dangerouslySetInnerHTML={{ __html: tenantThemeCss }}
          />
        )}
        {tenantCustomCss && (
          <style
            id={TENANT_CUSTOM_CSS_ELEMENT_ID}
            // Sanitized by buildCustomCssStyleSheet (no `</style`, `<script`,
            // `@import`, script URIs or off-origin url()).
            // biome-ignore lint/security/noDangerouslySetInnerHtml: sanitized custom CSS
            dangerouslySetInnerHTML={{ __html: tenantCustomCss }}
          />
        )}
        {tenantTheme.googleFontsUrl && (
          <>
            <link rel="preconnect" href="https://fonts.googleapis.com" />
            <link
              rel="preconnect"
              href="https://fonts.gstatic.com"
              crossOrigin="anonymous"
            />
            <link rel="stylesheet" href={tenantTheme.googleFontsUrl} />
          </>
        )}
      </head>
      <body
        className={`${GeistSans.variable} ${GeistSans.className} ${GeistMono.variable} antialiased`}
        suppressHydrationWarning
      >
        {apiOrigin && (
          <link rel="preconnect" href={apiOrigin} crossOrigin="anonymous" />
        )}
        <Suspense fallback={null}>
          <PortalAttribution />
        </Suspense>
        <QueryProvider>
          <TenantProvider
            initialTenant={initialTenant}
            initialTenantId={middlewareTenantId}
            initialTenantSlug={middlewareTenantSlug}
            initialLandingMode={middlewareLandingMode}
            initialActivePopupSlug={middlewareActivePopupSlug}
          >
            <GoogleAnalytics />
            <MetaPixel />
            <div className="w-full">{children}</div>
          </TenantProvider>
        </QueryProvider>
        <Toaster position="bottom-center" richColors />
      </body>
    </html>
  )
}
