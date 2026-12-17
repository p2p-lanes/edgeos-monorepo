"use client"

import type { StudioPreviewPage } from "@edgeos/shared-theme"
import { useCallback, useMemo, useState, useSyncExternalStore } from "react"
import { resolveThemeLogoUrl } from "@/lib/theme-logo"
import {
  getThemePreviewStateServerSnapshot,
  getThemePreviewStateSnapshot,
  postStudioPreviewNavigate,
  subscribeThemePreviewState,
} from "@/lib/theme-preview"
import { useOptionalTenant } from "@/providers/tenantProvider"
import ThemeProvider, { useResolvedTheme } from "@/providers/themeProvider"
import {
  isPortalPreviewPage,
  type PortalPreviewPage,
  StudioPreviewChrome,
} from "./StudioPreviewChrome"
import { resolveEventInfo } from "./StudioPreviewParts"
import {
  ApplicationScreen,
  CheckoutScreen,
  ComingSoonScreen,
  DirectoryScreen,
  EventsScreen,
  HomeScreen,
  LoginScreen,
  PassesScreen,
  ThankYouScreen,
} from "./StudioPreviewScreens"

function useStudioPreviewState() {
  return useSyncExternalStore(
    subscribeThemePreviewState,
    getThemePreviewStateSnapshot,
    getThemePreviewStateServerSnapshot,
  )
}

function StudioPreview({ initialPage }: { initialPage: StudioPreviewPage }) {
  const preview = useStudioPreviewState()
  const tenant = useOptionalTenant()?.tenant
  const theme = useResolvedTheme()

  // The screen follows the studio's latest request, but the admin can also
  // click around the preview's own navigation in between.
  const [page, setPage] = useState<StudioPreviewPage>(initialPage)
  const [requestedPage, setRequestedPage] = useState(preview.page)
  if (preview.page !== requestedPage) {
    setRequestedPage(preview.page)
    if (preview.page) setPage(preview.page)
  }

  // Same resolution as the live portal: the theme's logo for its mode, then
  // the other mode's, then the gathering / organization logo.
  const brandingLogo = resolveThemeLogoUrl(theme)
  const event = useMemo(() => {
    const info = resolveEventInfo(preview.eventInfo, tenant)
    return brandingLogo ? { ...info, logoUrl: brandingLogo } : info
  }, [preview.eventInfo, tenant, brandingLogo])

  const navigate = useCallback((next: PortalPreviewPage) => {
    setPage(next)
    postStudioPreviewNavigate(next)
  }, [])

  if (isPortalPreviewPage(page)) {
    return (
      <StudioPreviewChrome
        page={page}
        gatheringName={event.name}
        logoUrl={event.logoUrl}
        onNavigate={navigate}
      >
        {page === "home" && <HomeScreen event={event} onNavigate={navigate} />}
        {page === "application" && <ApplicationScreen event={event} />}
        {page === "passes" && <PassesScreen event={event} />}
        {page === "events" && <EventsScreen event={event} />}
        {page === "directory" && <DirectoryScreen />}
      </StudioPreviewChrome>
    )
  }

  switch (page) {
    case "login":
      return <LoginScreen event={event} />
    case "checkout":
      return <CheckoutScreen event={event} />
    case "thank-you":
      return <ThankYouScreen event={event} />
    case "coming-soon":
      return <ComingSoonScreen event={event} />
  }
}

/**
 * Read-only, sign-in-free gallery of the attendee portal's screens for the
 * backoffice Theme Studio. Every screen is built from the portal's own UI
 * components and theme tokens with sample content, so the studio can show
 * how a theme lands on pages that would otherwise need a session (or a real
 * order) to reach. The studio drives it over the live preview channel: the
 * theme, the screen (`page`) and the sample gathering (`eventInfo`).
 */
export default function StudioPreviewClient({
  initialPage,
}: {
  initialPage: StudioPreviewPage
}) {
  return (
    <ThemeProvider>
      <div data-studio-preview="">
        <StudioPreview initialPage={initialPage} />
      </div>
    </ThemeProvider>
  )
}
