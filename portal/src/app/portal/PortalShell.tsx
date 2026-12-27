"use client"

import { hasVisibleSurfaceBackground } from "@edgeos/shared-theme"
import { usePathname } from "next/navigation"
import type * as React from "react"
import Authentication from "@/components/Authentication"
import { PortalFooter } from "@/components/PortalFooter"
import ProfileCompletionReminder from "@/components/profile/ProfileCompletionReminder"
import HeaderBar from "@/components/Sidebar/HeaderBar"
import PortalTopNav from "@/components/Sidebar/PortalTopNav"
import { BackofficeSidebar } from "@/components/Sidebar/Sidebar"
import {
  SidebarInset,
  SidebarTrigger,
  useSidebar,
} from "@/components/Sidebar/SidebarComponents"
import { ThemeBackgroundLayer } from "@/components/ThemeBackgroundLayer"
import { cn } from "@/lib/utils"
import { useResolvedTheme } from "@/providers/themeProvider"
import Providers from "../../components/Providers"

/** Checkout keeps its immersive canvas without the Portal header, but below
 *  the sidebar's mobile breakpoint (lg) the sidebar is an off-canvas sheet and
 *  the header was its only trigger. This bar restores that trigger. On desktop
 *  it only shows while the user has collapsed the sidebar, so an open sidebar
 *  leaves the canvas clean and a collapsed one can always be reopened. Its
 *  height is published as `--checkout-chrome-top` on the scroll container so
 *  the checkout shell and skins with fixed chrome can make room for it. */
function CheckoutSidebarBar({ showOnDesktop }: { showOnDesktop: boolean }) {
  return (
    <div
      data-edgeos-part="checkout-sidebar-bar"
      className={cn(
        "portal-chrome flex h-12 shrink-0 items-center border-b bg-sidebar px-3 text-nav-text",
        !showOnDesktop && "lg:hidden",
      )}
    >
      <SidebarTrigger />
    </div>
  )
}

/**
 * The shell itself, rendered inside Providers so it can read the merged
 * tenant + gathering theme (`layout.portal_shell`, `backgrounds.portal`).
 */
function PortalShellFrame({
  children,
  isProfilePage,
  isCheckoutPage,
}: {
  children: React.ReactNode
  isProfilePage: boolean
  isCheckoutPage: boolean
}) {
  const theme = useResolvedTheme()
  const shell = theme.layout?.portal_shell ?? "sidebar"
  const { state: sidebarState } = useSidebar()
  // `icon_rail` and `top_nav` pin the desktop sidebar closed (see
  // Providers), so their desktop trigger would do nothing: only the
  // user-toggleable shells earn the bar on desktop once collapsed.
  const desktopSidebarToggleable = shell !== "icon_rail" && shell !== "top_nav"
  const showCheckoutBarOnDesktop =
    isCheckoutPage && desktopSidebarToggleable && sidebarState === "collapsed"
  const portalBackground = isCheckoutPage
    ? undefined
    : theme.backgrounds?.portal
  const hasBackground = hasVisibleSurfaceBackground(portalBackground)
  const showHeader = !isProfilePage && !isCheckoutPage
  const constrainWidth = !isCheckoutPage && Boolean(theme.layout?.content_width)
  // Checkout keeps its immersive canvas, so the branding footer only closes
  // the regular portal pages.
  const footerText = isCheckoutPage
    ? undefined
    : theme.branding?.footer_text?.trim()

  return (
    <>
      <BackofficeSidebar
        collapsible={shell === "top_nav" ? "offcanvas" : "icon"}
        variant={shell === "floating_sidebar" ? "floating" : "sidebar"}
      />
      <SidebarInset
        data-portal-shell={shell}
        className="portal-chrome max-h-svh overflow-hidden bg-muted/30 text-foreground"
      >
        {shell === "top_nav" && !isCheckoutPage && <PortalTopNav />}
        {showHeader && <HeaderBar />}
        {showHeader && <ProfileCompletionReminder />}
        {isCheckoutPage && (
          <CheckoutSidebarBar showOnDesktop={showCheckoutBarOnDesktop} />
        )}
        <div className="relative flex min-h-0 flex-1 flex-col bg-background">
          <ThemeBackgroundLayer background={portalBackground} />
          {/* `id` lets pages target this exact element for scroll-position
              save/restore. `document.querySelector("main")` would resolve to
              the outer <main> rendered by SidebarInset, which has
              overflow-hidden and never scrolls — so reads return 0 and
              writes are no-ops. Keep this id stable. */}
          <main
            id="portal-scroll"
            data-edgeos-part="main"
            className={cn(
              "portal-chrome relative flex flex-1 flex-col overflow-y-auto",
              hasBackground ? "bg-transparent" : "bg-background",
              isCheckoutPage &&
                (showCheckoutBarOnDesktop
                  ? "[--checkout-chrome-top:3rem]"
                  : "max-lg:[--checkout-chrome-top:3rem]"),
              // A page's fixed mobile bottom bar (`data-portal-bottom-bar`,
              // `h-16`) gets its exact room after everything, the footer
              // included, so the footer rests flush against it with no gap.
              "max-lg:has-[[data-portal-bottom-bar]]:pb-16",
            )}
          >
            {/* The page column grows to fill the viewport but never shrinks
                below its content, so the footer always follows the page's
                real bottom. As a flexed item its height is definite, so pages
                that fill the viewport with `h-full`/`min-h-full` still can,
                and their percentage height can no longer cap them at one
                viewport while the rest of the page paints past the footer.
                Only themes that choose a content width get the centered
                column: untouched portals keep their full-bleed pages, and
                checkout keeps its immersive canvas. A page that marks itself
                `data-portal-full-bleed` (an organizer's custom home, which
                lays out its own width) opts out of the column. */}
            <div
              data-portal-page
              className={cn(
                "w-full shrink-0 grow",
                constrainWidth &&
                  "mx-auto max-w-[var(--portal-content-max-width,80rem)] has-[[data-portal-full-bleed]]:max-w-none",
              )}
            >
              {children}
            </div>
            {footerText && <PortalFooter text={footerText} />}
          </main>
        </div>
      </SidebarInset>
    </>
  )
}

export default function PortalShell({
  children,
}: {
  children: React.ReactNode
}) {
  const pathname = usePathname()
  const isProfilePage = pathname === "/portal/profile"
  const segments = pathname.split("/").filter(Boolean)
  const isCheckoutPage =
    segments[0] === "portal" &&
    segments.length >= 4 &&
    ((segments[2] === "shop" && Boolean(segments[3])) ||
      (segments[2] === "passes" && segments[3] === "buy"))

  return (
    <Authentication>
      <Providers>
        <PortalShellFrame
          isProfilePage={isProfilePage}
          isCheckoutPage={isCheckoutPage}
        >
          {children}
        </PortalShellFrame>
      </Providers>
    </Authentication>
  )
}
