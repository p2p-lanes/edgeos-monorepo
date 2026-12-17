"use client"

import {
  hasVisibleSurfaceBackground,
  type PortalShellLayout,
  type StudioPreviewPage,
} from "@edgeos/shared-theme"
import {
  Bell,
  BookOpen,
  CalendarDays,
  ChevronRight,
  FileText,
  Home,
  type LucideIcon,
  MessageCircle,
  Ticket,
  Users,
} from "lucide-react"
import type { ReactNode } from "react"
import { PortalFooter } from "@/components/PortalFooter"
import { ThemeBackgroundLayer } from "@/components/ThemeBackgroundLayer"
import { isSidebarSurfaceDark, resolveThemeLogoUrl } from "@/lib/theme-logo"
import { cn } from "@/lib/utils"
import { useResolvedTheme } from "@/providers/themeProvider"
import { PreviewLogo } from "./StudioPreviewParts"

export type PortalPreviewPage = Extract<
  StudioPreviewPage,
  "home" | "application" | "passes" | "events" | "directory"
>

export const PORTAL_PREVIEW_PAGES: readonly PortalPreviewPage[] = [
  "home",
  "application",
  "passes",
  "events",
  "directory",
]

export function isPortalPreviewPage(
  page: StudioPreviewPage,
): page is PortalPreviewPage {
  return (PORTAL_PREVIEW_PAGES as readonly string[]).includes(page)
}

const NAV_ITEMS: readonly {
  page: PortalPreviewPage
  label: string
  icon: LucideIcon
}[] = [
  { page: "home", label: "Overview", icon: Home },
  { page: "application", label: "Application", icon: FileText },
  { page: "passes", label: "Passes", icon: Ticket },
  { page: "events", label: "Events", icon: CalendarDays },
  { page: "directory", label: "Directory", icon: Users },
]

const RESOURCE_ITEMS: readonly { label: string; icon: LucideIcon }[] = [
  { label: "Guidebook", icon: BookOpen },
  { label: "Community chat", icon: MessageCircle },
]

export const PAGE_TITLES: Record<PortalPreviewPage, string> = {
  home: "Overview",
  application: "Application",
  passes: "Passes",
  events: "Events",
  directory: "Directory",
}

const SHELLS: readonly PortalShellLayout[] = [
  "sidebar",
  "floating_sidebar",
  "top_nav",
  "icon_rail",
]

function resolveShell(value: unknown): PortalShellLayout {
  return SHELLS.includes(value as PortalShellLayout)
    ? (value as PortalShellLayout)
    : "sidebar"
}

function NavButton({
  item,
  active,
  compact = false,
  onNavigate,
}: {
  item: (typeof NAV_ITEMS)[number]
  active: boolean
  compact?: boolean
  onNavigate: (page: PortalPreviewPage) => void
}) {
  const Icon = item.icon
  return (
    <button
      type="button"
      data-edgeos-part="nav-item"
      aria-current={active ? "page" : undefined}
      aria-label={compact ? item.label : undefined}
      title={compact ? item.label : undefined}
      onClick={() => onNavigate(item.page)}
      className={cn(
        "flex items-center gap-3 rounded-md text-sm font-medium transition-colors",
        compact ? "size-10 justify-center" : "w-full px-3 py-2 text-left",
        active
          ? "bg-sidebar-accent text-sidebar-accent-foreground"
          : "text-sidebar-foreground/80 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
      )}
    >
      <Icon className="size-4 shrink-0" aria-hidden="true" />
      {!compact && <span className="truncate">{item.label}</span>}
    </button>
  )
}

function Sidebar({
  shell,
  page,
  gatheringName,
  logoUrl,
  onNavigate,
}: {
  shell: Exclude<PortalShellLayout, "top_nav">
  page: PortalPreviewPage
  gatheringName: string
  logoUrl: string | null
  onNavigate: (page: PortalPreviewPage) => void
}) {
  const rail = shell === "icon_rail"
  const floating = shell === "floating_sidebar"

  return (
    <aside
      data-edgeos-part="sidebar"
      data-sidebar-variant={floating ? "floating" : rail ? "rail" : "sidebar"}
      className={cn(
        "portal-chrome sticky hidden shrink-0 flex-col bg-sidebar text-sidebar-foreground md:flex",
        rail ? "w-16 items-center" : "w-64",
        floating
          ? "top-3 m-3 h-[calc(100svh-1.5rem)] rounded-[calc(var(--radius)+0.5rem)] border border-sidebar-border shadow-lg"
          : "top-0 h-svh border-r border-sidebar-border",
      )}
    >
      <div
        data-edgeos-part="sidebar-header"
        className={cn(
          "flex h-14 shrink-0 items-center gap-2 border-b border-sidebar-border",
          rail ? "w-full justify-center" : "px-4",
        )}
      >
        <span data-edgeos-part="popup-switcher-icon" className="shrink-0">
          <PreviewLogo url={logoUrl} name={gatheringName} className="size-8" />
        </span>
        {!rail && (
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold">{gatheringName}</p>
            <p className="truncate text-xs text-sidebar-foreground/60">
              Attendee portal
            </p>
          </div>
        )}
      </div>

      <nav
        aria-label="Portal navigation"
        className={cn(
          "flex flex-1 flex-col gap-1 overflow-y-auto py-3",
          rail ? "items-center px-2" : "px-3",
        )}
      >
        {!rail && (
          <p
            data-edgeos-part="eyebrow"
            className="portal-eyebrow px-3 pb-1 text-[11px] font-semibold text-sidebar-foreground/60"
          >
            Gathering
          </p>
        )}
        {NAV_ITEMS.map((item) => (
          <NavButton
            key={item.page}
            item={item}
            active={item.page === page}
            compact={rail}
            onNavigate={onNavigate}
          />
        ))}

        {!rail && (
          <>
            <p
              data-edgeos-part="eyebrow"
              className="portal-eyebrow mt-4 px-3 pb-1 text-[11px] font-semibold text-sidebar-foreground/60"
            >
              Resources
            </p>
            {RESOURCE_ITEMS.map(({ label, icon: Icon }) => (
              <span
                key={label}
                data-edgeos-part="nav-item"
                className="flex items-center gap-3 rounded-md px-3 py-2 text-sm text-sidebar-foreground/70"
              >
                <Icon className="size-4" aria-hidden="true" />
                {label}
              </span>
            ))}
          </>
        )}
      </nav>

      <div
        data-edgeos-part="sidebar-footer"
        className={cn(
          "flex shrink-0 items-center gap-3 border-t border-sidebar-border p-3",
          rail && "justify-center",
        )}
      >
        <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-semibold text-primary-foreground">
          AR
        </span>
        {!rail && (
          <div className="min-w-0 text-xs">
            <p className="truncate font-medium">Alex Rivera</p>
            <p className="truncate text-sidebar-foreground/60">
              alex@example.com
            </p>
          </div>
        )}
      </div>
    </aside>
  )
}

function TopNav({
  page,
  gatheringName,
  logoUrl,
  onNavigate,
}: {
  page: PortalPreviewPage
  gatheringName: string
  logoUrl: string | null
  onNavigate: (page: PortalPreviewPage) => void
}) {
  return (
    <div
      data-edgeos-part="top-nav"
      className="portal-chrome flex h-14 shrink-0 items-center gap-4 border-b border-sidebar-border bg-sidebar px-4 text-sidebar-foreground sm:px-6"
    >
      <div className="flex shrink-0 items-center gap-2">
        <PreviewLogo url={logoUrl} name={gatheringName} className="size-7" />
        <span className="hidden max-w-[12rem] truncate text-sm font-semibold sm:inline">
          {gatheringName}
        </span>
      </div>
      <nav
        aria-label="Portal navigation"
        className="no-scrollbar flex min-w-0 flex-1 items-center gap-1 overflow-x-auto"
      >
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon
          const active = item.page === page
          return (
            <button
              key={item.page}
              type="button"
              data-edgeos-part="nav-item"
              aria-current={active ? "page" : undefined}
              onClick={() => onNavigate(item.page)}
              className={cn(
                "inline-flex shrink-0 items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
                active
                  ? "bg-sidebar-accent text-sidebar-accent-foreground"
                  : "text-sidebar-foreground/80 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
              )}
            >
              <Icon className="size-4" aria-hidden="true" />
              {item.label}
            </button>
          )
        })}
      </nav>
    </div>
  )
}

function HeaderBar({
  page,
  gatheringName,
  showMobileNav,
  onNavigate,
}: {
  page: PortalPreviewPage
  gatheringName: string
  showMobileNav: boolean
  onNavigate: (page: PortalPreviewPage) => void
}) {
  return (
    <header
      data-edgeos-part="header"
      className="portal-chrome sticky top-0 z-20 flex h-14 shrink-0 items-center gap-3 border-b bg-sidebar/95 px-4 text-nav-text backdrop-blur sm:px-6"
    >
      {/* Same colours as the live breadcrumb (`BreadcrumbList` is muted,
          `BreadcrumbPage` is the foreground), not the header's nav text. */}
      <ol className="flex min-w-0 flex-1 items-center gap-1.5 text-sm text-muted-foreground">
        <li className="hidden truncate sm:block">{gatheringName}</li>
        <li aria-hidden="true" className="hidden sm:block">
          <ChevronRight className="size-4" />
        </li>
        <li
          className="truncate font-normal text-foreground"
          aria-current="page"
        >
          {PAGE_TITLES[page]}
        </li>
      </ol>
      {showMobileNav && (
        <nav
          aria-label="Portal navigation (compact)"
          className="flex items-center gap-1 md:hidden"
        >
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon
            return (
              <button
                key={item.page}
                type="button"
                aria-label={item.label}
                onClick={() => onNavigate(item.page)}
                className={cn(
                  "flex size-8 items-center justify-center rounded-md",
                  item.page === page
                    ? "bg-sidebar-accent text-sidebar-accent-foreground"
                    : "text-nav-text-secondary",
                )}
              >
                <Icon className="size-4" aria-hidden="true" />
              </button>
            )
          })}
        </nav>
      )}
      <span className="relative flex size-8 items-center justify-center rounded-md text-nav-text-secondary">
        <Bell className="size-4" aria-hidden="true" />
        <span className="absolute top-1.5 right-1.5 size-1.5 rounded-full bg-primary" />
      </span>
    </header>
  )
}

/**
 * The attendee portal's frame (sidebar / top bar, header, themed backdrop and
 * content column), mirroring `PortalShell` without its auth gate and data
 * providers so the studio can show it with sample content.
 */
export function StudioPreviewChrome({
  page,
  gatheringName,
  logoUrl,
  onNavigate,
  children,
}: {
  page: PortalPreviewPage
  gatheringName: string
  logoUrl: string | null
  onNavigate: (page: PortalPreviewPage) => void
  children: ReactNode
}) {
  const theme = useResolvedTheme()
  const shell = resolveShell(theme.layout?.portal_shell)
  const portalBackground = theme.backgrounds?.portal
  const hasBackground = hasVisibleSurfaceBackground(portalBackground)
  const constrainWidth = Boolean(theme.layout?.content_width)
  const footerText = theme.branding?.footer_text?.trim()
  // The sidebar / top nav may be dark on a light theme (or the reverse), so
  // its logo follows that surface rather than the page's colour mode.
  const chromeLogoUrl =
    resolveThemeLogoUrl(theme, null, {
      darkSurface: isSidebarSurfaceDark(theme),
    }) ?? logoUrl

  return (
    <div
      data-portal-shell={shell}
      className={cn(
        "flex min-h-svh w-full text-foreground",
        shell === "floating_sidebar" ? "bg-muted/60" : "bg-muted/30",
      )}
    >
      {shell !== "top_nav" && (
        <Sidebar
          shell={shell}
          page={page}
          gatheringName={gatheringName}
          logoUrl={chromeLogoUrl}
          onNavigate={onNavigate}
        />
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        {shell === "top_nav" && (
          <TopNav
            page={page}
            gatheringName={gatheringName}
            logoUrl={chromeLogoUrl}
            onNavigate={onNavigate}
          />
        )}
        <HeaderBar
          page={page}
          gatheringName={gatheringName}
          showMobileNav={shell !== "top_nav"}
          onNavigate={onNavigate}
        />
        <div className="relative flex min-h-0 flex-1 flex-col bg-background">
          <ThemeBackgroundLayer background={portalBackground} />
          <main
            data-edgeos-part="main"
            className={cn(
              "portal-chrome relative flex flex-1 flex-col",
              hasBackground ? "bg-transparent" : "bg-background",
            )}
          >
            {/* The screens size their grids against this column, not the
                viewport: the studio embeds the preview in a narrow pane, and
                the sidebar eats into the width a viewport query would see. */}
            <div
              className={cn(
                "@container w-full min-w-0 px-4 py-6 sm:px-8 sm:py-8",
                constrainWidth
                  ? "mx-auto max-w-[var(--portal-content-max-width,80rem)]"
                  : "max-w-6xl",
              )}
            >
              {children}
            </div>
            {footerText && (
              <PortalFooter text={footerText} className="mt-auto" />
            )}
          </main>
        </div>
      </div>
    </div>
  )
}
