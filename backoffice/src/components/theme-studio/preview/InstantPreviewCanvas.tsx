import {
  type BadgeStyle,
  type ButtonStyle,
  buildCustomCssStyleSheet,
  buildGoogleFontsUrl,
  type CardStyle,
  extractThemeFontFamilies,
  pickReadableForeground,
  resolveThemeCssVars,
  resolveThemeDataAttributes,
  type ThemeConfig,
} from "@edgeos/shared-theme"
import {
  ArrowLeft,
  Calendar,
  CheckCircle2,
  ClipboardList,
  Clock,
  Compass,
  Home,
  Mail,
  MapPin,
  Search,
  Sparkles,
  Ticket,
  Users,
} from "lucide-react"
import { type CSSProperties, type ReactNode, useEffect, useMemo } from "react"
import { cn } from "@/lib/utils"
import type {
  PreviewPageId,
  PreviewViewport,
  StudioPreviewEventInfo,
} from "../types"
import { StudioBackgroundLayer } from "./StudioBackgroundLayer"

const GOOGLE_FONT_LINK_ID = "edgeos-theme-studio-fonts"

const STAGE_KEYFRAME_PREFIX = "edgeos-stage-"

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
}

/**
 * Isolates tenant Custom CSS inside `@scope` and prefixes any `@keyframes`
 * names so tenant animations work in Instant Stage without colliding with
 * global backoffice keyframes.
 */
function scopeInstantStageCss(css: string): string {
  if (!css) return ""
  const keyframesBlocks: string[] = []
  const renamed = new Map<string, string>()
  let out = ""
  let i = 0
  while (i < css.length) {
    const rest = css.slice(i)
    const match =
      /^(@(?:-webkit-)?keyframes\s+)(['"]?)([A-Za-z_-][A-Za-z0-9_-]*)\2(\s*\{)/i.exec(
        rest,
      )
    if (!match) {
      out += css[i]
      i += 1
      continue
    }
    const [fullMatch, directive, _quote, name, openBrace] = match
    const prefixedName = `${STAGE_KEYFRAME_PREFIX}${name}`
    renamed.set(name, prefixedName)
    let depth = 1
    let j = i + fullMatch.length
    while (j < css.length && depth > 0) {
      if (css[j] === "{") depth += 1
      else if (css[j] === "}") depth -= 1
      j += 1
    }
    const bodyAndClose = css.slice(i + fullMatch.length, j)
    keyframesBlocks.push(
      `${directive}${prefixedName}${openBrace}${bodyAndClose}`,
    )
    i = j
  }
  let scopedBody = out.trim()
  if (scopedBody && renamed.size > 0) {
    scopedBody = scopedBody.replace(
      /(animation(?:-name)?\s*:[^;{}]+)/gi,
      (decl) => {
        let updated = decl
        for (const [origName, prefixedName] of renamed) {
          const pattern = new RegExp(
            `(?<![A-Za-z0-9_-])${escapeRegExp(origName)}(?![A-Za-z0-9_-])`,
            "g",
          )
          updated = updated.replace(pattern, prefixedName)
        }
        return updated
      },
    )
  }
  const parts: string[] = []
  if (keyframesBlocks.length > 0) {
    parts.push(keyframesBlocks.join("\n"))
  }
  if (scopedBody) {
    parts.push(
      `@scope ([data-testid="instant-preview-canvas"]) {\n${scopedBody}\n}`,
    )
  }
  return parts.join("\n")
}

function useLiveGoogleFonts(theme: ThemeConfig) {
  const href = useMemo(() => {
    const families = extractThemeFontFamilies(theme, { alreadyExpanded: true })
    return buildGoogleFontsUrl(families)
  }, [theme])

  useEffect(() => {
    if (typeof document === "undefined") return
    if (!href) {
      document.getElementById(GOOGLE_FONT_LINK_ID)?.remove()
      return
    }
    let link = document.getElementById(
      GOOGLE_FONT_LINK_ID,
    ) as HTMLLinkElement | null
    if (!link) {
      link = document.createElement("link")
      link.id = GOOGLE_FONT_LINK_ID
      link.rel = "stylesheet"
      document.head.appendChild(link)
    }
    if (link.href !== href) {
      link.href = href
    }
  }, [href])

  useEffect(() => {
    return () => {
      if (typeof document !== "undefined") {
        document.getElementById(GOOGLE_FONT_LINK_ID)?.remove()
      }
    }
  }, [])
}

function getCardStyleProps(
  cardStyle: CardStyle | undefined,
  isDark: boolean,
): CSSProperties {
  const baseRadius = "var(--border-radius, 0.75rem)"
  switch (cardStyle) {
    case "flat":
      return {
        backgroundColor: "var(--muted)",
        borderRadius: baseRadius,
        border: "1px solid transparent",
      }
    case "elevated":
      return {
        backgroundColor: "var(--card)",
        borderRadius: baseRadius,
        border: "1px solid color-mix(in oklab, var(--border) 50%, transparent)",
        boxShadow: isDark
          ? "0 12px 32px rgba(0,0,0,0.45)"
          : "0 10px 28px rgba(15,23,42,0.08)",
      }
    case "glass":
      return {
        backgroundColor: "color-mix(in oklab, var(--card) 72%, transparent)",
        backdropFilter: "blur(14px)",
        borderRadius: baseRadius,
        border:
          "1px solid color-mix(in oklab, var(--foreground) 16%, transparent)",
      }
    case "brutalist":
      return {
        backgroundColor: "var(--card)",
        borderRadius: "0px",
        border: "2px solid var(--foreground)",
        boxShadow: "4px 4px 0 0 var(--foreground)",
      }
    default:
      return {
        backgroundColor: "var(--card)",
        borderRadius: baseRadius,
        border: "1px solid var(--border)",
      }
  }
}

function getButtonStyleProps(
  buttonStyle: ButtonStyle | undefined,
): CSSProperties {
  const radius = "var(--radius, 0.5rem)"
  switch (buttonStyle) {
    case "soft":
      return {
        backgroundColor: "color-mix(in oklab, var(--primary) 16%, transparent)",
        color: "var(--primary)",
        borderRadius: radius,
        border:
          "1px solid color-mix(in oklab, var(--primary) 28%, transparent)",
      }
    case "outline":
      return {
        backgroundColor: "transparent",
        color: "var(--primary)",
        borderRadius: radius,
        border: "1.5px solid var(--primary)",
      }
    case "gradient":
      return {
        backgroundImage:
          "linear-gradient(135deg, var(--primary), var(--accent, var(--primary)))",
        color: "var(--primary-foreground)",
        borderRadius: radius,
      }
    default:
      return {
        backgroundColor: "var(--primary)",
        color: "var(--primary-foreground)",
        borderRadius: radius,
      }
  }
}

function getBadgeStyleProps(
  badgeStyle: BadgeStyle | undefined,
  tone: "accent" | "muted" | "primary" = "accent",
): CSSProperties {
  const borderRadius =
    badgeStyle === "square"
      ? "0px"
      : badgeStyle === "rounded"
        ? "6px"
        : "9999px"

  if (badgeStyle === "outline") {
    const strokeColor =
      tone === "primary"
        ? "var(--primary)"
        : tone === "muted"
          ? "var(--muted-foreground)"
          : "var(--foreground)"
    return {
      borderRadius,
      backgroundColor: "transparent",
      color: strokeColor,
      border: `1px solid color-mix(in oklab, ${strokeColor} 45%, transparent)`,
    }
  }

  if (tone === "primary") {
    return {
      borderRadius,
      backgroundColor: "var(--primary)",
      color: "var(--primary-foreground)",
    }
  }
  if (tone === "muted") {
    return {
      borderRadius,
      backgroundColor: "var(--muted)",
      color: "var(--muted-foreground)",
    }
  }
  return {
    borderRadius,
    backgroundColor: "var(--accent)",
    color: "var(--accent-foreground)",
  }
}

function PreviewLogo({
  theme,
  isDark,
  fallbackName,
  fallbackLogoUrl,
}: {
  theme: ThemeConfig
  isDark: boolean
  fallbackName: string
  fallbackLogoUrl?: string | null
}) {
  const logoUrl = isDark
    ? (theme.branding?.logo_dark_url ??
      theme.branding?.logo_light_url ??
      fallbackLogoUrl)
    : (theme.branding?.logo_light_url ??
      theme.branding?.logo_dark_url ??
      fallbackLogoUrl)

  if (logoUrl) {
    return (
      <img
        src={logoUrl}
        alt={fallbackName}
        className="h-6 max-w-[120px] object-contain"
      />
    )
  }

  return (
    <div className="flex min-w-0 max-w-full items-center gap-1.5">
      <span
        className="flex h-6 w-6 shrink-0 items-center justify-center text-[11px] font-bold"
        style={{
          backgroundColor: "var(--primary)",
          color: "var(--primary-foreground)",
          borderRadius: "var(--radius, 0.5rem)",
        }}
      >
        {fallbackName.slice(0, 1).toUpperCase()}
      </span>
      <span
        className="text-xs font-semibold"
        style={{ fontFamily: "var(--theme-font-heading-family, inherit)" }}
      >
        {fallbackName}
      </span>
    </div>
  )
}

export function InstantPreviewCanvas({
  effectiveTheme,
  page,
  viewport,
  eventInfo,
}: {
  effectiveTheme: ThemeConfig
  page: PreviewPageId
  viewport: PreviewViewport
  eventInfo: StudioPreviewEventInfo
}) {
  useLiveGoogleFonts(effectiveTheme)

  const cssVars = useMemo(
    () => resolveThemeCssVars(effectiveTheme, { alreadyExpanded: true }),
    [effectiveTheme],
  )
  const dataAttrs = useMemo(
    () => resolveThemeDataAttributes(effectiveTheme, { alreadyExpanded: true }),
    [effectiveTheme],
  )
  const customCss = useMemo(() => {
    const sheet = buildCustomCssStyleSheet(
      effectiveTheme.custom_css,
      effectiveTheme.custom_css_enabled !== false,
    )
    return scopeInstantStageCss(sheet)
  }, [effectiveTheme.custom_css, effectiveTheme.custom_css_enabled])

  const isDark = dataAttrs.mode === "dark" && "--background" in cssVars
  const isMobile = viewport === "mobile"
  const density = dataAttrs.density ?? "comfortable"
  const cardCss = getCardStyleProps(dataAttrs.cardStyle, isDark)
  const buttonCss = getButtonStyleProps(dataAttrs.buttonStyle)
  const badgeStyle = dataAttrs.badgeStyle

  const padClass =
    density === "compact" ? "p-3" : density === "airy" ? "p-6" : "p-4"
  const gapClass =
    density === "compact" ? "gap-2.5" : density === "airy" ? "gap-5" : "gap-3.5"

  const headingStyle: CSSProperties = {
    fontFamily:
      "var(--theme-font-heading-family, var(--theme-font-family, inherit))",
    fontWeight: "var(--theme-heading-weight, 600)" as unknown as number,
    letterSpacing: "var(--theme-heading-tracking, -0.02em)",
  }

  const eyebrowClass = cn(
    "text-[11px] font-medium",
    dataAttrs.uppercaseEyebrows && "uppercase tracking-widest",
  )

  const containerStyle: CSSProperties = {
    ...(cssVars as CSSProperties),
    backgroundColor: "var(--background, #ffffff)",
    color: "var(--foreground, #0f172a)",
    fontFamily: "var(--theme-font-family, system-ui, sans-serif)",
    fontSize: "var(--theme-font-base-size, 15px)",
  }

  const brandName = eventInfo.tenantName || eventInfo.name || "EdgeOS"
  const gatheringName = eventInfo.name || "Summer Gathering"
  const tagline =
    eventInfo.tagline ||
    "A curated month of talks, workshops, and community living."
  const location = eventInfo.location || "Lisbon, Portugal"

  return (
    <div
      data-testid="instant-preview-canvas"
      data-theme-mode={isDark ? "dark" : "light"}
      data-card-style={dataAttrs.cardStyle ?? "bordered"}
      data-badge-style={dataAttrs.badgeStyle ?? "pill"}
      data-portal-shell={dataAttrs.portalShell ?? "sidebar"}
      className="@container/canvas relative flex min-h-full w-full min-w-0 flex-col overflow-hidden wrap-anywhere"
      style={containerStyle}
    >
      {customCss && (
        <style data-testid="instant-preview-custom-css">{customCss}</style>
      )}
      {page === "login" && (
        <LoginPreview
          theme={effectiveTheme}
          isDark={isDark}
          isMobile={isMobile}
          brandName={brandName}
          logoUrl={eventInfo.logo_url}
          gatheringName={gatheringName}
          cardCss={cardCss}
          buttonCss={buttonCss}
          headingStyle={headingStyle}
          eyebrowClass={eyebrowClass}
        />
      )}

      {page === "home" && (
        <PortalHomePreview
          theme={effectiveTheme}
          isDark={isDark}
          isMobile={isMobile}
          brandName={brandName}
          logoUrl={eventInfo.logo_url}
          gatheringName={gatheringName}
          tagline={tagline}
          location={location}
          padClass={padClass}
          gapClass={gapClass}
          cardCss={cardCss}
          buttonCss={buttonCss}
          badgeStyle={badgeStyle}
          headingStyle={headingStyle}
          eyebrowClass={eyebrowClass}
        />
      )}

      {page === "application" && (
        <ApplicationPreview
          theme={effectiveTheme}
          isDark={isDark}
          isMobile={isMobile}
          brandName={brandName}
          logoUrl={eventInfo.logo_url}
          gatheringName={gatheringName}
          padClass={padClass}
          gapClass={gapClass}
          cardCss={cardCss}
          buttonCss={buttonCss}
          badgeStyle={badgeStyle}
          headingStyle={headingStyle}
          eyebrowClass={eyebrowClass}
        />
      )}

      {page === "passes" && (
        <PassesPreview
          theme={effectiveTheme}
          isDark={isDark}
          isMobile={isMobile}
          brandName={brandName}
          logoUrl={eventInfo.logo_url}
          gatheringName={gatheringName}
          location={location}
          padClass={padClass}
          gapClass={gapClass}
          cardCss={cardCss}
          buttonCss={buttonCss}
          badgeStyle={badgeStyle}
          headingStyle={headingStyle}
          eyebrowClass={eyebrowClass}
        />
      )}

      {page === "events" && (
        <EventsPreview
          theme={effectiveTheme}
          isDark={isDark}
          isMobile={isMobile}
          brandName={brandName}
          logoUrl={eventInfo.logo_url}
          location={location}
          padClass={padClass}
          gapClass={gapClass}
          cardCss={cardCss}
          buttonCss={buttonCss}
          badgeStyle={badgeStyle}
          headingStyle={headingStyle}
          eyebrowClass={eyebrowClass}
        />
      )}

      {page === "directory" && (
        <DirectoryPreview
          theme={effectiveTheme}
          isDark={isDark}
          isMobile={isMobile}
          brandName={brandName}
          logoUrl={eventInfo.logo_url}
          gatheringName={gatheringName}
          padClass={padClass}
          gapClass={gapClass}
          cardCss={cardCss}
          badgeStyle={badgeStyle}
          headingStyle={headingStyle}
          eyebrowClass={eyebrowClass}
        />
      )}

      {page === "coming-soon" && (
        <ComingSoonPreview
          theme={effectiveTheme}
          isDark={isDark}
          brandName={brandName}
          logoUrl={eventInfo.logo_url}
          gatheringName={gatheringName}
          tagline={tagline}
          cardCss={cardCss}
          buttonCss={buttonCss}
          badgeStyle={badgeStyle}
          headingStyle={headingStyle}
          eyebrowClass={eyebrowClass}
        />
      )}

      {page === "checkout" && (
        <CheckoutPreview
          theme={effectiveTheme}
          isDark={isDark}
          brandName={brandName}
          logoUrl={eventInfo.logo_url}
          gatheringName={gatheringName}
          flowName={eventInfo.flowName || "Standard Passes"}
          cardCss={cardCss}
          buttonCss={buttonCss}
          headingStyle={headingStyle}
          eyebrowClass={eyebrowClass}
        />
      )}

      {page === "thank-you" && (
        <ThankYouPreview
          theme={effectiveTheme}
          isDark={isDark}
          brandName={brandName}
          logoUrl={eventInfo.logo_url}
          gatheringName={gatheringName}
          cardCss={cardCss}
          buttonCss={buttonCss}
          headingStyle={headingStyle}
          eyebrowClass={eyebrowClass}
        />
      )}
    </div>
  )
}

function LoginPreview({
  theme,
  isDark,
  isMobile,
  brandName,
  logoUrl,
  gatheringName,
  cardCss,
  buttonCss,
  headingStyle,
  eyebrowClass,
}: {
  theme: ThemeConfig
  isDark: boolean
  isMobile: boolean
  brandName: string
  logoUrl?: string | null
  gatheringName: string
  cardCss: CSSProperties
  buttonCss: CSSProperties
  headingStyle: CSSProperties
  eyebrowClass: string
}) {
  const layout = theme.layout?.login_layout ?? "split"
  const headline =
    theme.branding?.login_headline || `Welcome to ${gatheringName}`
  const subtitle =
    theme.branding?.login_subtitle ||
    "Sign in with your email to manage your passes, profile, and schedule."
  const loginBg = theme.backgrounds?.login ?? theme.backgrounds?.portal

  if (layout === "split" && !isMobile) {
    const panelColor =
      loginBg?.type === "solid" && loginBg.color
        ? pickReadableForeground(loginBg.color)
        : "var(--sidebar-foreground)"
    return (
      <div
        data-edgeos-part="login-page"
        className="relative grid min-h-[540px] flex-1 grid-cols-1 @xl/canvas:grid-cols-2"
      >
        <div
          className="relative flex min-w-0 flex-col justify-between gap-5 overflow-hidden p-7"
          style={{
            backgroundColor: "var(--sidebar, var(--muted))",
            color: panelColor,
          }}
        >
          <StudioBackgroundLayer background={loginBg} />
          <div className="relative z-10">
            <PreviewLogo
              theme={theme}
              isDark={isDark}
              fallbackName={brandName}
              fallbackLogoUrl={logoUrl}
            />
          </div>
          <div className="relative z-10 space-y-2">
            <p
              data-edgeos-part="eyebrow"
              className={eyebrowClass}
              style={{ opacity: 0.8 }}
            >
              Attendee Portal
            </p>
            <h2
              data-edgeos-part="page-title"
              className="text-2xl leading-tight"
              style={headingStyle}
            >
              {headline}
            </h2>
            <p className="text-xs leading-relaxed" style={{ opacity: 0.8 }}>
              {subtitle}
            </p>
          </div>
          <p
            data-edgeos-part="footer"
            className="relative z-10 text-[11px]"
            style={{ opacity: 0.8 }}
          >
            {theme.branding?.footer_text || `© ${brandName}`}
          </p>
        </div>

        <div className="relative flex min-w-0 items-center justify-center p-5 @2xl/canvas:p-8">
          <div
            data-edgeos-part="login-card"
            className="min-w-0 overflow-hidden w-full max-w-xs space-y-4 p-5"
            style={cardCss}
          >
            <div className="space-y-1">
              <h3 className="text-base" style={headingStyle}>
                Sign in
              </h3>
              <p
                className="text-xs"
                style={{ color: "var(--muted-foreground)" }}
              >
                We&apos;ll send a one-time code to your inbox.
              </p>
            </div>
            <div className="space-y-2">
              <div
                data-edgeos-part="input"
                className="flex min-h-9 items-center gap-2 px-3 py-1 text-xs"
                style={{
                  borderRadius: "var(--radius, 0.5rem)",
                  border: "1px solid var(--border)",
                  backgroundColor: "var(--background)",
                  color: "var(--muted-foreground)",
                }}
              >
                <Mail className="h-3.5 w-3.5" />
                you@example.com
              </div>
              <div
                data-edgeos-part="button-primary"
                className="flex min-h-9 max-w-full items-center justify-center py-1 text-center text-xs font-medium"
                style={buttonCss}
              >
                Continue with email
              </div>
            </div>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div
      data-edgeos-part="login-page"
      className="relative flex min-h-[540px] flex-1 flex-col items-center justify-center p-6"
    >
      <StudioBackgroundLayer background={loginBg} />
      <div
        data-edgeos-part="login-card"
        className={cn(
          "relative z-10 w-full min-w-0 space-y-4 overflow-hidden",
          layout === "minimal" ? "max-w-xs text-center" : "max-w-sm p-6",
        )}
        style={layout === "minimal" ? undefined : cardCss}
      >
        <div
          className={cn(
            "flex",
            layout === "minimal" ? "justify-center" : "justify-start",
          )}
        >
          <PreviewLogo
            theme={theme}
            isDark={isDark}
            fallbackName={brandName}
            fallbackLogoUrl={logoUrl}
          />
        </div>
        <div className="space-y-1">
          <h2
            data-edgeos-part="page-title"
            className="text-xl leading-tight"
            style={headingStyle}
          >
            {headline}
          </h2>
          <p className="text-xs" style={{ color: "var(--muted-foreground)" }}>
            {subtitle}
          </p>
        </div>
        <div className="space-y-2">
          <div
            data-edgeos-part="input"
            className="flex min-h-9 items-center gap-2 px-3 py-1 text-xs"
            style={{
              borderRadius: "var(--radius, 0.5rem)",
              border: "1px solid var(--border)",
              backgroundColor: "var(--background)",
              color: "var(--muted-foreground)",
            }}
          >
            <Mail className="h-3.5 w-3.5" />
            you@example.com
          </div>
          <div
            data-edgeos-part="button-primary"
            className="flex min-h-9 max-w-full items-center justify-center py-1 text-center text-xs font-medium"
            style={buttonCss}
          >
            Continue with email
          </div>
        </div>
        {theme.branding?.footer_text && (
          <p
            data-edgeos-part="footer"
            className="pt-2 text-center text-[10px]"
            style={{ color: "var(--muted-foreground)" }}
          >
            {theme.branding.footer_text}
          </p>
        )}
      </div>
    </div>
  )
}

type PortalNavKey = "home" | "application" | "passes" | "events" | "directory"

function PortalShellPreview({
  theme,
  isDark,
  isMobile,
  brandName,
  logoUrl,
  activeNav,
  padClass,
  gapClass,
  children,
}: {
  theme: ThemeConfig
  isDark: boolean
  isMobile: boolean
  brandName: string
  logoUrl?: string | null
  activeNav: PortalNavKey
  padClass: string
  gapClass: string
  children: ReactNode
}) {
  const shell = isMobile ? "top_nav" : (theme.layout?.portal_shell ?? "sidebar")
  const sidebarBg = theme.colors?.sidebar_background_color
  const sidebarIsDark = sidebarBg
    ? pickReadableForeground(sidebarBg) === "#ffffff"
    : isDark
  const navItems: { key: PortalNavKey; icon: typeof Home; label: string }[] = [
    { key: "home", icon: Home, label: "Overview" },
    { key: "application", icon: ClipboardList, label: "Application" },
    { key: "passes", icon: Ticket, label: "My Passes" },
    { key: "events", icon: Calendar, label: "Schedule" },
    { key: "directory", icon: Users, label: "Directory" },
  ]

  const content = (
    <div
      data-edgeos-part="main"
      className="relative flex min-h-0 min-w-0 flex-1 flex-col"
    >
      <div
        className={cn(
          "@container mx-auto flex w-full min-w-0 flex-col",
          padClass,
          gapClass,
        )}
        style={{
          maxWidth:
            theme.layout?.content_width === "focused"
              ? "36rem"
              : theme.layout?.content_width === "wide"
                ? "100%"
                : "48rem",
        }}
      >
        {children}

        {theme.branding?.footer_text && (
          <footer
            data-edgeos-part="footer"
            className="pt-2 text-center text-[11px]"
            style={{ color: "var(--muted-foreground)" }}
          >
            {theme.branding.footer_text}
          </footer>
        )}
      </div>
    </div>
  )

  return (
    <div className="relative flex min-h-[540px] min-w-0 flex-1">
      <StudioBackgroundLayer background={theme.backgrounds?.portal} />

      <div
        className={cn(
          "relative z-10 flex min-w-0 flex-1 flex-col",
          shell !== "top_nav" && "@lg/canvas:flex-row",
        )}
      >
        <header
          data-edgeos-part="top-nav"
          className={cn(
            "flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-2 px-4 py-2",
            shell !== "top_nav" && "@lg/canvas:hidden",
          )}
          style={{
            backgroundColor: "var(--sidebar)",
            color: "var(--sidebar-foreground)",
            borderBottom: "1px solid var(--sidebar-border)",
          }}
        >
          <PreviewLogo
            theme={theme}
            isDark={sidebarIsDark}
            fallbackName={brandName}
            fallbackLogoUrl={logoUrl}
          />
          {shell === "top_nav" && !isMobile && (
            <nav className="flex flex-wrap items-center gap-1">
              {navItems.map((item) => (
                <span
                  key={item.key}
                  data-edgeos-part="nav-item"
                  className="shrink-0 whitespace-nowrap rounded px-2 py-1 text-[11px] font-medium"
                  style={
                    item.key === activeNav
                      ? {
                          backgroundColor: "var(--sidebar-primary)",
                          color: "var(--sidebar-primary-foreground)",
                          borderRadius: "var(--radius, 0.5rem)",
                        }
                      : undefined
                  }
                >
                  {item.label}
                </span>
              ))}
            </nav>
          )}
        </header>

        {(shell === "sidebar" || shell === "floating_sidebar") && (
          <aside
            data-edgeos-part="sidebar"
            className={cn(
              "hidden w-44 shrink-0 flex-col gap-3 p-3 @lg/canvas:flex",
              shell === "floating_sidebar" && "m-3 shadow-sm",
            )}
            style={{
              backgroundColor: "var(--sidebar)",
              color: "var(--sidebar-foreground)",
              borderRight:
                shell === "sidebar"
                  ? "1px solid var(--sidebar-border)"
                  : undefined,
              border:
                shell === "floating_sidebar"
                  ? "1px solid var(--sidebar-border)"
                  : undefined,
              borderRadius:
                shell === "floating_sidebar"
                  ? "var(--border-radius, 0.75rem)"
                  : undefined,
            }}
          >
            <div data-edgeos-part="sidebar-header">
              <PreviewLogo
                theme={theme}
                isDark={sidebarIsDark}
                fallbackName={brandName}
                fallbackLogoUrl={logoUrl}
              />
            </div>
            <nav className="flex flex-1 flex-col gap-1">
              {navItems.map((item) => {
                const Icon = item.icon
                const active = item.key === activeNav
                return (
                  <div
                    key={item.key}
                    data-edgeos-part="nav-item"
                    className="flex items-center gap-2 px-2 py-1.5 text-xs font-medium"
                    style={
                      active
                        ? {
                            backgroundColor: "var(--sidebar-primary)",
                            color: "var(--sidebar-primary-foreground)",
                            borderRadius: "var(--radius, 0.5rem)",
                          }
                        : { opacity: 0.8 }
                    }
                  >
                    <Icon className="h-3.5 w-3.5" />
                    <span>{item.label}</span>
                  </div>
                )
              })}
            </nav>
            <div
              data-edgeos-part="sidebar-footer"
              className="mt-auto border-t pt-2.5 text-[11px] opacity-75"
              style={{ borderColor: "var(--sidebar-border)" }}
            >
              <div className="truncate font-medium">Alex Rivera</div>
              <div className="truncate text-[10px] opacity-75">
                alex@example.com
              </div>
            </div>
          </aside>
        )}

        {shell === "icon_rail" && (
          <aside
            data-edgeos-part="sidebar"
            className="hidden w-13 shrink-0 flex-col items-center gap-3 py-3 @lg/canvas:flex"
            style={{
              backgroundColor: "var(--sidebar)",
              color: "var(--sidebar-foreground)",
              borderRight: "1px solid var(--sidebar-border)",
            }}
          >
            <div data-edgeos-part="sidebar-header">
              <span
                className="flex h-7 w-7 items-center justify-center text-xs font-bold"
                style={{
                  backgroundColor: "var(--primary)",
                  color: "var(--primary-foreground)",
                  borderRadius: "var(--radius, 0.5rem)",
                }}
              >
                {brandName.slice(0, 1).toUpperCase()}
              </span>
            </div>
            <nav className="flex flex-1 flex-col items-center gap-1.5">
              {navItems.map((item) => {
                const Icon = item.icon
                const active = item.key === activeNav
                return (
                  <span
                    key={item.key}
                    data-edgeos-part="nav-item"
                    title={item.label}
                    className="flex h-8 w-8 items-center justify-center"
                    style={
                      active
                        ? {
                            backgroundColor: "var(--sidebar-primary)",
                            color: "var(--sidebar-primary-foreground)",
                            borderRadius: "var(--radius, 0.5rem)",
                          }
                        : { opacity: 0.7 }
                    }
                  >
                    <Icon className="h-3.5 w-3.5" />
                  </span>
                )
              })}
            </nav>
            <div
              data-edgeos-part="sidebar-footer"
              className="mt-auto flex h-7 w-7 items-center justify-center rounded-full text-[10px] font-semibold opacity-80"
              style={{
                backgroundColor: "var(--sidebar-accent, var(--muted))",
                color: "var(--sidebar-foreground)",
              }}
              title="Alex Rivera"
            >
              AR
            </div>
          </aside>
        )}

        {content}
      </div>
    </div>
  )
}

function PortalHomePreview({
  theme,
  isDark,
  isMobile,
  brandName,
  logoUrl,
  gatheringName,
  tagline,
  location,
  padClass,
  gapClass,
  cardCss,
  buttonCss,
  badgeStyle,
  headingStyle,
  eyebrowClass,
}: {
  theme: ThemeConfig
  isDark: boolean
  isMobile: boolean
  brandName: string
  logoUrl?: string | null
  gatheringName: string
  tagline: string
  location: string
  padClass: string
  gapClass: string
  cardCss: CSSProperties
  buttonCss: CSSProperties
  badgeStyle?: BadgeStyle
  headingStyle: CSSProperties
  eyebrowClass: string
}) {
  return (
    <PortalShellPreview
      theme={theme}
      isDark={isDark}
      isMobile={isMobile}
      brandName={brandName}
      logoUrl={logoUrl}
      activeNav="home"
      padClass={padClass}
      gapClass={gapClass}
    >
      {/* Hero Card */}
      <div
        data-edgeos-part="event-card"
        className="relative min-w-0 overflow-hidden p-5"
        style={cardCss}
      >
        <StudioBackgroundLayer background={theme.backgrounds?.hero} />
        <div className="relative z-10 flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span
              data-edgeos-part="badge"
              className={cn(
                eyebrowClass,
                "inline-flex shrink-0 items-center gap-1 whitespace-nowrap px-2 py-0.5",
              )}
              style={getBadgeStyleProps(badgeStyle, "accent")}
            >
              <Sparkles className="h-3 w-3" />
              Registration Open
            </span>
            <span
              className="inline-flex items-center gap-1 text-[11px]"
              style={{
                color: "var(--muted-foreground)",
                fontFamily: "var(--theme-font-mono-family, monospace)",
              }}
            >
              <MapPin className="h-3 w-3 shrink-0" />
              {location}
            </span>
          </div>
          <h1
            data-edgeos-part="page-title"
            className="leading-tight"
            style={{
              ...headingStyle,
              fontSize:
                "calc(var(--theme-font-base-size, 15px) * var(--theme-font-heading-scale, 1.5))",
            }}
          >
            {gatheringName}
          </h1>
          <p
            className="max-w-lg text-xs leading-relaxed"
            style={{ color: "var(--muted-foreground)" }}
          >
            {tagline}
          </p>
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <span
              data-edgeos-part="button-primary"
              className="inline-flex min-h-8 max-w-full items-center justify-center py-1 text-center px-3.5 text-xs font-medium"
              style={buttonCss}
            >
              Explore Passes
            </span>
            <span
              className="inline-flex min-h-8 max-w-full items-center justify-center py-1 text-center px-3 text-xs font-medium"
              style={{
                borderRadius: "var(--radius, 0.5rem)",
                backgroundColor: "var(--secondary)",
                color: "var(--secondary-foreground)",
              }}
            >
              View Schedule
            </span>
          </div>
        </div>
      </div>

      {/* Info Cards Grid */}
      <div className="grid grid-cols-1 gap-3 @lg:grid-cols-2">
        <div
          data-edgeos-part="card"
          className="min-w-0 overflow-hidden space-y-2 p-4"
          style={cardCss}
        >
          <p
            data-edgeos-part="eyebrow"
            className={eyebrowClass}
            style={{ color: "var(--muted-foreground)" }}
          >
            Your Pass
          </p>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm" style={headingStyle}>
              Full Month Resident
            </span>
            <span
              className="text-xs font-semibold"
              style={{
                color: "var(--primary)",
                fontFamily: "var(--theme-font-mono-family, monospace)",
              }}
            >
              $1,200
            </span>
          </div>
          <p
            className="text-[11px]"
            style={{ color: "var(--muted-foreground)" }}
          >
            Includes co-working access, daily sessions, and community dinners.
          </p>
        </div>

        <div
          data-edgeos-part="card"
          className="min-w-0 overflow-hidden space-y-2 p-4"
          style={cardCss}
        >
          <p
            data-edgeos-part="eyebrow"
            className={eyebrowClass}
            style={{ color: "var(--muted-foreground)" }}
          >
            Up Next
          </p>
          <div className="text-sm" style={headingStyle}>
            Opening Keynote & Welcome Mixer
          </div>
          <p
            className="text-[11px]"
            style={{ color: "var(--muted-foreground)" }}
          >
            Main Courtyard · 18:00 — Meet fellow builders and organizers.
          </p>
        </div>
      </div>
    </PortalShellPreview>
  )
}

function ApplicationPreview({
  theme,
  isDark,
  isMobile,
  brandName,
  logoUrl,
  gatheringName,
  padClass,
  gapClass,
  cardCss,
  buttonCss,
  badgeStyle,
  headingStyle,
  eyebrowClass,
}: {
  theme: ThemeConfig
  isDark: boolean
  isMobile: boolean
  brandName: string
  logoUrl?: string | null
  gatheringName: string
  padClass: string
  gapClass: string
  cardCss: CSSProperties
  buttonCss: CSSProperties
  badgeStyle?: BadgeStyle
  headingStyle: CSSProperties
  eyebrowClass: string
}) {
  const fieldBoxStyle: CSSProperties = {
    borderRadius: "var(--radius, 0.5rem)",
    border: "1px solid var(--border)",
    backgroundColor: "var(--background)",
    color: "var(--muted-foreground)",
  }

  return (
    <PortalShellPreview
      theme={theme}
      isDark={isDark}
      isMobile={isMobile}
      brandName={brandName}
      logoUrl={logoUrl}
      activeNav="application"
      padClass={padClass}
      gapClass={gapClass}
    >
      <div className="space-y-1">
        <p
          data-edgeos-part="eyebrow"
          className={eyebrowClass}
          style={{ color: "var(--muted-foreground)" }}
        >
          Application Form
        </p>
        <h1
          data-edgeos-part="page-title"
          className="text-xl leading-tight"
          style={headingStyle}
        >
          Apply to {gatheringName}
        </h1>
        <p className="text-xs" style={{ color: "var(--muted-foreground)" }}>
          Tell us about your work and what you hope to build with the community.
        </p>
      </div>

      {/* Stepper indicator */}
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        {["1. Profile", "2. Motivation", "3. Review"].map((step, idx) => (
          <span
            key={step}
            data-edgeos-part="badge"
            className="shrink-0 whitespace-nowrap px-2.5 py-0.5 font-medium"
            style={getBadgeStyleProps(
              badgeStyle,
              idx === 0 ? "primary" : "muted",
            )}
          >
            {step}
          </span>
        ))}
      </div>

      <div
        data-edgeos-part="card"
        className="@container min-w-0 overflow-hidden space-y-3.5 p-5"
        style={cardCss}
      >
        <div className="grid grid-cols-1 gap-3 @lg:grid-cols-2">
          <div className="space-y-1">
            <div className="text-[11px] font-medium">Full name</div>
            <div
              data-edgeos-part="input"
              className="flex min-h-8 items-center px-2.5 py-1 text-xs"
              style={fieldBoxStyle}
            >
              Alex Rivera
            </div>
          </div>
          <div className="space-y-1">
            <div className="text-[11px] font-medium">Role / Organization</div>
            <div
              data-edgeos-part="input"
              className="flex min-h-8 items-center px-2.5 py-1 text-xs"
              style={fieldBoxStyle}
            >
              Protocol Researcher
            </div>
          </div>
        </div>

        <div className="space-y-1">
          <div className="text-[11px] font-medium">
            What brings you to {gatheringName}?
          </div>
          <div
            data-edgeos-part="input"
            className="min-h-[68px] p-2.5 text-xs leading-relaxed"
            style={fieldBoxStyle}
          >
            Excited to collaborate on open-source tooling, host a small
            workshop, and connect with fellow builders.
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
          <span
            className="inline-flex min-h-8 max-w-full items-center justify-center py-1 text-center px-3 text-xs font-medium"
            style={{
              borderRadius: "var(--radius, 0.5rem)",
              backgroundColor: "var(--secondary)",
              color: "var(--secondary-foreground)",
            }}
          >
            Save Draft
          </span>
          <span
            data-edgeos-part="button-primary"
            className="inline-flex min-h-8 max-w-full items-center justify-center py-1 text-center px-4 text-xs font-medium"
            style={buttonCss}
          >
            Submit Application
          </span>
        </div>
      </div>
    </PortalShellPreview>
  )
}

function PassesPreview({
  theme,
  isDark,
  isMobile,
  brandName,
  logoUrl,
  gatheringName,
  location,
  padClass,
  gapClass,
  cardCss,
  buttonCss,
  badgeStyle,
  headingStyle,
  eyebrowClass,
}: {
  theme: ThemeConfig
  isDark: boolean
  isMobile: boolean
  brandName: string
  logoUrl?: string | null
  gatheringName: string
  location: string
  padClass: string
  gapClass: string
  cardCss: CSSProperties
  buttonCss: CSSProperties
  badgeStyle?: BadgeStyle
  headingStyle: CSSProperties
  eyebrowClass: string
}) {
  return (
    <PortalShellPreview
      theme={theme}
      isDark={isDark}
      isMobile={isMobile}
      brandName={brandName}
      logoUrl={logoUrl}
      activeNav="passes"
      padClass={padClass}
      gapClass={gapClass}
    >
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div className="space-y-1">
          <p
            data-edgeos-part="eyebrow"
            className={eyebrowClass}
            style={{ color: "var(--muted-foreground)" }}
          >
            Passes & Tickets
          </p>
          <h1
            data-edgeos-part="page-title"
            className="text-xl leading-tight"
            style={headingStyle}
          >
            Your Passes
          </h1>
        </div>
        <span
          data-edgeos-part="button-primary"
          className="inline-flex min-h-8 max-w-full items-center justify-center py-1 text-center px-3.5 text-xs font-medium"
          style={buttonCss}
        >
          Buy Additional Pass
        </span>
      </div>

      {/* Active Pass Card */}
      <div
        data-edgeos-part="card"
        className="min-w-0 overflow-hidden space-y-3 p-4"
        style={cardCss}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Ticket className="h-4 w-4" style={{ color: "var(--primary)" }} />
            <span className="text-sm font-semibold" style={headingStyle}>
              Full Month Resident
            </span>
          </div>
          <span
            data-edgeos-part="badge"
            className="shrink-0 whitespace-nowrap px-2 py-0.5 text-[10px] font-medium"
            style={getBadgeStyleProps(badgeStyle, "accent")}
          >
            Confirmed
          </span>
        </div>
        <div
          className="flex flex-wrap items-center gap-3 text-[11px]"
          style={{
            color: "var(--muted-foreground)",
            fontFamily: "var(--theme-font-mono-family, monospace)",
          }}
        >
          <span>{gatheringName}</span>
          <span>{location}</span>
          <span className="shrink-0 whitespace-nowrap">#PASS-4082</span>
        </div>
      </div>

      {/* Add-on / Available Passes */}
      <div className="grid grid-cols-1 gap-3 @lg:grid-cols-2">
        {[
          {
            name: "Co-Working Upgrade",
            price: "$180",
            desc: "Dedicated desk and 24/7 studio access.",
          },
          {
            name: "Guest Day Pass",
            price: "$95",
            desc: "Bring a friend for talks and evening mixer.",
          },
        ].map((item) => (
          <div
            key={item.name}
            data-edgeos-part="card"
            className="min-w-0 overflow-hidden flex flex-col justify-between gap-2.5 p-4"
            style={cardCss}
          >
            <div className="space-y-1">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold" style={headingStyle}>
                  {item.name}
                </span>
                <span
                  className="text-xs font-bold"
                  style={{
                    color: "var(--primary)",
                    fontFamily: "var(--theme-font-mono-family, monospace)",
                  }}
                >
                  {item.price}
                </span>
              </div>
              <p
                className="text-[11px]"
                style={{ color: "var(--muted-foreground)" }}
              >
                {item.desc}
              </p>
            </div>
            <span
              className="inline-flex min-h-7 max-w-full w-fit items-center justify-center py-1 text-center px-3 text-[11px] font-medium"
              style={{
                borderRadius: "var(--radius, 0.5rem)",
                backgroundColor: "var(--secondary)",
                color: "var(--secondary-foreground)",
              }}
            >
              Select
            </span>
          </div>
        ))}
      </div>
    </PortalShellPreview>
  )
}

function EventsPreview({
  theme,
  isDark,
  isMobile,
  brandName,
  logoUrl,
  location,
  padClass,
  gapClass,
  cardCss,
  buttonCss,
  badgeStyle,
  headingStyle,
  eyebrowClass,
}: {
  theme: ThemeConfig
  isDark: boolean
  isMobile: boolean
  brandName: string
  logoUrl?: string | null
  location: string
  padClass: string
  gapClass: string
  cardCss: CSSProperties
  buttonCss: CSSProperties
  badgeStyle?: BadgeStyle
  headingStyle: CSSProperties
  eyebrowClass: string
}) {
  const sampleEvents = [
    {
      time: "10:00 – 11:30",
      tag: "Workshop",
      title: "Designing Resilient Local-First Apps",
      venue: "Studio North",
      going: true,
    },
    {
      time: "14:00 – 15:30",
      tag: "Talk",
      title: "Governance Experiments in Popup Villages",
      venue: "Main Hall",
      going: false,
    },
    {
      time: "18:30 – 21:00",
      tag: "Social",
      title: "Community Family Dinner & Lightning Demos",
      venue: location,
      going: true,
    },
  ]

  return (
    <PortalShellPreview
      theme={theme}
      isDark={isDark}
      isMobile={isMobile}
      brandName={brandName}
      logoUrl={logoUrl}
      activeNav="events"
      padClass={padClass}
      gapClass={gapClass}
    >
      <div className="space-y-2">
        <p
          data-edgeos-part="eyebrow"
          className={eyebrowClass}
          style={{ color: "var(--muted-foreground)" }}
        >
          Events & Schedule
        </p>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1
            data-edgeos-part="page-title"
            className="text-xl leading-tight"
            style={headingStyle}
          >
            Gathering Schedule
          </h1>
          <div className="flex flex-wrap items-center gap-1">
            {["Today", "Workshops", "Social"].map((filter, idx) => (
              <span
                key={filter}
                data-edgeos-part="badge"
                className="shrink-0 whitespace-nowrap px-2.5 py-0.5 text-[11px] font-medium"
                style={getBadgeStyleProps(
                  badgeStyle,
                  idx === 0 ? "primary" : "muted",
                )}
              >
                {filter}
              </span>
            ))}
          </div>
        </div>
      </div>

      <div className="flex flex-col gap-2.5">
        {sampleEvents.map((ev) => (
          <div
            key={ev.title}
            data-edgeos-part="card"
            className="min-w-0 overflow-hidden flex flex-wrap items-center justify-between gap-2 p-3.5"
            style={cardCss}
          >
            <div className="min-w-0 flex-1 basis-44 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className="inline-flex items-center gap-1 text-[11px]"
                  style={{
                    color: "var(--muted-foreground)",
                    fontFamily: "var(--theme-font-mono-family, monospace)",
                  }}
                >
                  <Clock className="h-3 w-3" />
                  {ev.time}
                </span>
                <span
                  data-edgeos-part="badge"
                  className="shrink-0 whitespace-nowrap px-2 py-0.5 text-[10px] font-medium"
                  style={getBadgeStyleProps(badgeStyle, "accent")}
                >
                  {ev.tag}
                </span>
              </div>
              <div className="text-sm" style={headingStyle}>
                {ev.title}
              </div>
              <div
                className="flex items-center gap-1 text-[11px]"
                style={{ color: "var(--muted-foreground)" }}
              >
                <MapPin className="h-3 w-3 shrink-0" />
                {ev.venue}
              </div>
            </div>
            <span
              data-edgeos-part={ev.going ? undefined : "button-primary"}
              className="inline-flex min-h-7 max-w-full shrink-0 items-center justify-center py-1 text-center px-3 text-[11px] font-medium"
              style={
                ev.going
                  ? {
                      borderRadius: "var(--radius, 0.5rem)",
                      backgroundColor: "var(--secondary)",
                      color: "var(--secondary-foreground)",
                    }
                  : buttonCss
              }
            >
              {ev.going ? "Going" : "RSVP"}
            </span>
          </div>
        ))}
      </div>
    </PortalShellPreview>
  )
}

function DirectoryPreview({
  theme,
  isDark,
  isMobile,
  brandName,
  logoUrl,
  gatheringName,
  padClass,
  gapClass,
  cardCss,
  badgeStyle,
  headingStyle,
  eyebrowClass,
}: {
  theme: ThemeConfig
  isDark: boolean
  isMobile: boolean
  brandName: string
  logoUrl?: string | null
  gatheringName: string
  padClass: string
  gapClass: string
  cardCss: CSSProperties
  badgeStyle?: BadgeStyle
  headingStyle: CSSProperties
  eyebrowClass: string
}) {
  const people = [
    {
      initials: "AR",
      name: "Alex Rivera",
      role: "Protocol Researcher",
      tags: ["Systems", "Governance"],
    },
    {
      initials: "ML",
      name: "Maya Lin",
      role: "Design Technologist",
      tags: ["UI", "Hardware"],
    },
    {
      initials: "SO",
      name: "Sam Okafor",
      role: "Climate Founder",
      tags: ["Energy", "Policy"],
    },
    {
      initials: "EC",
      name: "Elena Costa",
      role: "Community Architect",
      tags: ["Culture", "Writing"],
    },
  ]

  return (
    <PortalShellPreview
      theme={theme}
      isDark={isDark}
      isMobile={isMobile}
      brandName={brandName}
      logoUrl={logoUrl}
      activeNav="directory"
      padClass={padClass}
      gapClass={gapClass}
    >
      <div className="space-y-2">
        <p
          data-edgeos-part="eyebrow"
          className={eyebrowClass}
          style={{ color: "var(--muted-foreground)" }}
        >
          Community
        </p>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1
            data-edgeos-part="page-title"
            className="text-xl leading-tight"
            style={headingStyle}
          >
            Attendee Directory
          </h1>
          <div
            data-edgeos-part="input"
            className="flex min-h-8 min-w-0 max-w-full items-center gap-1.5 px-2.5 py-1 text-xs"
            style={{
              borderRadius: "var(--radius, 0.5rem)",
              border: "1px solid var(--border)",
              backgroundColor: "var(--background)",
              color: "var(--muted-foreground)",
            }}
          >
            <Search className="h-3.5 w-3.5 shrink-0" />
            <span>Search {gatheringName}…</span>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 @lg:grid-cols-2 @3xl:grid-cols-3">
        {people.map((person) => (
          <div
            key={person.name}
            data-edgeos-part="card"
            className="min-w-0 overflow-hidden flex items-start gap-3 p-3.5"
            style={cardCss}
          >
            <span
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-xs font-semibold"
              style={{
                backgroundColor: "var(--primary)",
                color: "var(--primary-foreground)",
              }}
            >
              {person.initials}
            </span>
            <div className="min-w-0 space-y-1">
              <div className="text-sm" style={headingStyle}>
                {person.name}
              </div>
              <div
                className="text-[11px]"
                style={{ color: "var(--muted-foreground)" }}
              >
                {person.role}
              </div>
              <div className="flex flex-wrap gap-1 pt-0.5">
                {person.tags.map((tag) => (
                  <span
                    key={tag}
                    data-edgeos-part="badge"
                    className="shrink-0 whitespace-nowrap px-2 py-0.5 text-[10px]"
                    style={getBadgeStyleProps(badgeStyle, "muted")}
                  >
                    {tag}
                  </span>
                ))}
              </div>
            </div>
          </div>
        ))}
      </div>
    </PortalShellPreview>
  )
}

function ThankYouPreview({
  theme,
  isDark,
  brandName,
  logoUrl,
  gatheringName,
  cardCss,
  buttonCss,
  headingStyle,
  eyebrowClass,
}: {
  theme: ThemeConfig
  isDark: boolean
  brandName: string
  logoUrl?: string | null
  gatheringName: string
  cardCss: CSSProperties
  buttonCss: CSSProperties
  headingStyle: CSSProperties
  eyebrowClass: string
}) {
  const thankYou = theme.thank_you as
    | {
        title?: string
        description?: string
        background?: { color?: string }
        text_color?: string
        accent_color?: string
      }
    | undefined

  const bgLayer =
    theme.backgrounds?.thank_you ??
    theme.backgrounds?.checkout ??
    theme.backgrounds?.portal

  return (
    <div
      data-edgeos-part="main"
      className="relative flex min-h-[540px] flex-1 items-center justify-center p-6"
      style={{
        backgroundColor: thankYou?.background?.color ?? undefined,
        color: thankYou?.text_color ?? undefined,
      }}
    >
      <StudioBackgroundLayer background={bgLayer} />
      <div
        data-edgeos-part="card"
        className="min-w-0 overflow-hidden relative z-10 flex w-full max-w-md flex-col items-center gap-4 p-7 text-center"
        style={cardCss}
      >
        <PreviewLogo
          theme={theme}
          isDark={isDark}
          fallbackName={brandName}
          fallbackLogoUrl={logoUrl}
        />
        <span
          className="flex h-11 w-11 items-center justify-center rounded-full"
          style={{
            backgroundColor:
              "color-mix(in oklab, var(--primary) 14%, transparent)",
            color: thankYou?.accent_color ?? "var(--primary)",
          }}
        >
          <CheckCircle2 className="h-6 w-6" />
        </span>
        <div className="space-y-1.5">
          <p
            data-edgeos-part="eyebrow"
            className={eyebrowClass}
            style={{ color: "var(--muted-foreground)" }}
          >
            Confirmation
          </p>
          <h1
            data-edgeos-part="page-title"
            className="text-2xl leading-tight"
            style={headingStyle}
          >
            {thankYou?.title || "You're all set!"}
          </h1>
          <p
            className="text-xs leading-relaxed"
            style={{ color: "var(--muted-foreground)" }}
          >
            {thankYou?.description ||
              `Your pass for ${gatheringName} is confirmed. Check your inbox for your receipt and portal link.`}
          </p>
        </div>

        <div
          className="flex w-full flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-xs"
          style={{
            borderRadius: "var(--radius, 0.5rem)",
            backgroundColor: "var(--muted)",
          }}
        >
          <span className="font-medium">Full Month Resident</span>
          <span
            className="font-semibold"
            style={{ fontFamily: "var(--theme-font-mono-family, monospace)" }}
          >
            $1,200.00
          </span>
        </div>

        <div
          data-edgeos-part="button-primary"
          className="inline-flex min-h-9 max-w-full items-center justify-center py-1 text-center px-5 text-xs font-medium"
          style={buttonCss}
        >
          Go to Attendee Portal
        </div>
      </div>
    </div>
  )
}

function ComingSoonPreview({
  theme,
  isDark,
  brandName,
  logoUrl,
  gatheringName,
  tagline,
  cardCss,
  buttonCss,
  badgeStyle,
  headingStyle,
  eyebrowClass,
}: {
  theme: ThemeConfig
  isDark: boolean
  brandName: string
  logoUrl?: string | null
  gatheringName: string
  tagline: string
  cardCss: CSSProperties
  buttonCss: CSSProperties
  badgeStyle?: BadgeStyle
  headingStyle: CSSProperties
  eyebrowClass: string
}) {
  return (
    <div
      data-edgeos-part="main"
      className="relative flex min-h-[540px] flex-1 items-center justify-center p-6"
    >
      <StudioBackgroundLayer background={theme.backgrounds?.portal} />
      <div
        data-edgeos-part="card"
        className="min-w-0 overflow-hidden relative z-10 flex max-w-md flex-col items-center gap-4 p-7 text-center"
        style={cardCss}
      >
        <PreviewLogo
          theme={theme}
          isDark={isDark}
          fallbackName={brandName}
          fallbackLogoUrl={logoUrl}
        />
        <span
          data-edgeos-part="badge"
          className={cn(
            eyebrowClass,
            "inline-flex shrink-0 items-center gap-1 whitespace-nowrap px-2.5 py-0.5",
          )}
          style={getBadgeStyleProps(badgeStyle, "accent")}
        >
          <Compass className="h-3 w-3" />
          Coming Soon
        </span>
        <h1
          data-edgeos-part="page-title"
          className="text-2xl leading-tight"
          style={headingStyle}
        >
          {gatheringName}
        </h1>
        <p
          className="text-xs leading-relaxed"
          style={{ color: "var(--muted-foreground)" }}
        >
          {tagline}
        </p>
        <div
          data-edgeos-part="button-primary"
          className="inline-flex min-h-9 max-w-full items-center justify-center py-1 text-center px-4 text-xs font-medium"
          style={buttonCss}
        >
          Notify me when applications open
        </div>
      </div>
    </div>
  )
}

function CheckoutPreview({
  theme,
  isDark,
  brandName,
  logoUrl,
  gatheringName,
  flowName,
  cardCss,
  buttonCss,
  headingStyle,
  eyebrowClass,
}: {
  theme: ThemeConfig
  isDark: boolean
  brandName: string
  logoUrl?: string | null
  gatheringName: string
  flowName: string
  cardCss: CSSProperties
  buttonCss: CSSProperties
  headingStyle: CSSProperties
  eyebrowClass: string
}) {
  const isStepper = theme.checkout_shell === "stepper"
  const isAmanita = theme.checkout_skin === "amanita"
  const checkoutBg = theme.backgrounds?.checkout ?? theme.backgrounds?.portal
  const thankYou = theme.thank_you as
    | {
        title?: string
        description?: string
        background?: { color?: string }
        text_color?: string
        accent_color?: string
      }
    | undefined

  return (
    <div
      data-edgeos-part="checkout-page"
      className="relative flex min-h-[540px] flex-1 flex-col"
    >
      <StudioBackgroundLayer background={checkoutBg} />

      {/* Checkout Navbar */}
      <header
        data-edgeos-part="header"
        className="relative z-10 flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-2 px-4 py-2"
        style={{
          backgroundColor: "var(--checkout-navbar-bg, var(--background))",
          borderBottom: "1px solid var(--border)",
        }}
      >
        <div className="flex items-center gap-2.5">
          <span
            data-edgeos-part="checkout-back"
            className="inline-flex shrink-0 items-center gap-1 text-[11px] font-medium opacity-75"
            style={{
              color: "var(--checkout-subtitle, var(--muted-foreground))",
            }}
          >
            <ArrowLeft className="h-3 w-3" />
            Back
          </span>
          <PreviewLogo
            theme={theme}
            isDark={isDark}
            fallbackName={brandName}
            fallbackLogoUrl={logoUrl}
          />
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {["Passes", "Details", "Pay"].map((step, idx) => (
            <span
              key={step}
              data-edgeos-part="checkout-step-pill"
              className="shrink-0 whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-medium"
              style={
                idx === 0
                  ? {
                      backgroundColor:
                        "var(--checkout-badge-bg, var(--primary))",
                      color:
                        "var(--checkout-nav-text, var(--primary-foreground))",
                    }
                  : {
                      color:
                        "var(--checkout-subtitle, var(--muted-foreground))",
                    }
              }
            >
              {isStepper ? `${idx + 1}. ${step}` : step}
            </span>
          ))}
        </div>
      </header>

      {/* Main Checkout Content */}
      <div
        data-edgeos-part="main"
        className="@container relative z-10 mx-auto flex w-full max-w-2xl flex-1 flex-col gap-4 p-5"
      >
        <div
          data-edgeos-part="checkout-step-header"
          className={cn(
            "relative space-y-1",
            theme.checkout_watermark_visible !== false && "min-h-14 pr-16",
          )}
        >
          {theme.checkout_watermark_visible !== false && (
            <span
              aria-hidden="true"
              data-edgeos-part="checkout-watermark"
              className="pointer-events-none absolute -top-2 right-0 select-none text-5xl font-black leading-tight tracking-tighter"
              style={{
                color:
                  "var(--checkout-watermark, color-mix(in oklab, var(--foreground) 8%, transparent))",
              }}
            >
              01
            </span>
          )}
          <p
            data-edgeos-part="eyebrow"
            className={eyebrowClass}
            style={{
              color: "var(--checkout-subtitle, var(--muted-foreground))",
            }}
          >
            {flowName} · {isStepper ? "Stepper" : "Scrolly"}
            {isAmanita ? " · Amanita" : ""}
          </p>
          <h1
            data-edgeos-part="page-title"
            className="text-xl leading-tight"
            style={{
              ...headingStyle,
              color: "var(--checkout-title, var(--foreground))",
            }}
          >
            {gatheringName}
          </h1>
        </div>

        <div className="grid grid-cols-1 gap-3 @lg:grid-cols-2">
          {[
            { name: "Week 1 Pass", price: "$450", selected: true },
            { name: "Full Month Pass", price: "$1,200", selected: false },
          ].map((pass) => (
            <div
              key={pass.name}
              data-edgeos-part="checkout-card"
              className="min-w-0 overflow-hidden flex flex-col justify-between gap-2 p-4"
              style={{
                ...cardCss,
                backgroundColor: "var(--step-card-bg, var(--card))",
                color: "var(--step-card-fg, var(--card-foreground))",
                outline: pass.selected ? "2px solid var(--primary)" : undefined,
              }}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold">{pass.name}</span>
                <span
                  className="text-xs font-bold"
                  style={{
                    fontFamily: "var(--theme-font-mono-family, monospace)",
                  }}
                >
                  {pass.price}
                </span>
              </div>
              <p
                className="text-[11px]"
                style={{ color: "var(--muted-foreground)" }}
              >
                Access to all sessions, workshops, and community spaces.
              </p>
            </div>
          ))}
        </div>

        {/* Miniature Thank-You preview when configured */}
        {thankYou && (thankYou.title || thankYou.description) && (
          <div
            data-edgeos-part="checkout-card"
            className="min-w-0 overflow-hidden flex items-start gap-2.5 p-3.5"
            style={{
              ...cardCss,
              backgroundColor: thankYou.background?.color ?? "var(--card)",
              color: thankYou.text_color ?? "var(--card-foreground)",
            }}
          >
            <CheckCircle2
              className="mt-0.5 h-4 w-4 shrink-0"
              style={{ color: thankYou.accent_color ?? "var(--primary)" }}
            />
            <div className="min-w-0">
              <div className="text-xs font-semibold">
                {thankYou.title || "Payment completed"}
              </div>
              {thankYou.description && (
                <p className="mt-0.5 text-[11px] opacity-80">
                  {thankYou.description}
                </p>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Checkout Bottom Bar */}
      <div
        className="relative z-10 mt-auto flex flex-wrap items-center justify-between gap-2 px-4 py-3"
        style={{
          backgroundColor:
            "var(--checkout-bottom-bar-bg, var(--checkout-footer-bg, var(--card)))",
          color: "var(--checkout-bottom-bar-text, var(--foreground))",
          borderTop: "1px solid var(--border)",
        }}
      >
        <div>
          <div className="text-[10px] opacity-75">Total due</div>
          <div
            className="text-sm font-bold"
            style={{ fontFamily: "var(--theme-font-mono-family, monospace)" }}
          >
            $450.00
          </div>
        </div>
        <span
          data-edgeos-part="checkout-cta"
          className="inline-flex min-h-8 max-w-full items-center justify-center py-1 text-center px-4 text-xs font-semibold"
          style={buttonCss}
        >
          Continue to Payment
        </span>
      </div>
    </div>
  )
}
