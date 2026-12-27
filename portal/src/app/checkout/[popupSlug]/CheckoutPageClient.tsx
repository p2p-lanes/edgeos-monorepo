"use client"

import Link from "next/link"
import { usePathname } from "next/navigation"
import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import { ApiError, type CheckoutRuntimeResponse } from "@/client"
import { resolvePortalBackHref } from "@/components/checkout-flow/CheckoutBackToPortalLink"
import { OpenCheckoutRuntime } from "@/components/checkout-flow/OpenCheckoutRuntime"
import { TicketSalesComingSoon } from "@/components/checkout-flow/TicketSalesComingSoon"
import { Button } from "@/components/ui/button"
import { Loader } from "@/components/ui/Loader"
import useAuth from "@/hooks/useAuth"
import {
  resolveRequestLanguage,
  subscribeRequestLanguage,
} from "@/lib/language-storage"
import { getAuthRedirectPath } from "@/lib/safe-return-to"
import { useOptionalTenant } from "@/providers/tenantProvider"
import ThemeProvider, { type ThemeConfig } from "@/providers/themeProvider"
import { ApplicationCheckoutRedirect } from "./ApplicationCheckoutRedirect"
import { CheckoutShell } from "./CheckoutShell"
import { useCheckoutRuntime } from "./hooks/useCheckoutRuntime"
import { UpsaleCheckoutRedirect } from "./UpsaleCheckoutRedirect"

interface CheckoutPageClientProps {
  popupSlug: string
  /**
   * Canonical sales flow URL segment.
   */
  flowSlug: string
  initialRuntime?: CheckoutRuntimeResponse
  initialDataUpdatedAt?: number
  /** Language the server render fetched `initialRuntime` in, if any. */
  initialRuntimeLanguage?: string | null
  /** Show server-authoritative estimate/definitive status in an authenticated shell. */
  showQuoteStatus?: boolean
  /** Where successful open-ticketing purchases should return. */
  returnContext?: "direct" | "portal"
}

export default function CheckoutPageClient({
  popupSlug,
  flowSlug,
  initialRuntime,
  initialDataUpdatedAt,
  initialRuntimeLanguage = null,
  showQuoteStatus = false,
  returnContext = "direct",
}: CheckoutPageClientProps) {
  const { t } = useTranslation()
  // Resolved in a state initializer rather than an effect so the very first
  // client render already keys on the right language — the rendered output is
  // identical either way (initialRuntime drives it), so hydration is safe.
  // The subscription re-keys on a mid-session switch, which is what keeps a
  // language's payload from being cached under another language's key.
  const [language, setLanguage] = useState(resolveRequestLanguage)
  useEffect(() => {
    setLanguage(resolveRequestLanguage())
    return subscribeRequestLanguage(() => setLanguage(resolveRequestLanguage()))
  }, [])

  // The server had no access to localStorage, so it may have rendered in a
  // different language than the visitor's stored choice. Keep showing that
  // payload (a spinner would be worse) but hand it over already stale, so
  // react-query refetches on mount instead of sitting on it for the staleTime.
  const initialMatchesLanguage = language === initialRuntimeLanguage

  const {
    data: runtime,
    isLoading,
    isError,
    error,
  } = useCheckoutRuntime(popupSlug, {
    language,
    flowSlug,
    initialData: initialRuntime,
    initialDataUpdatedAt: initialMatchesLanguage ? initialDataUpdatedAt : 0,
  })
  const { user } = useAuth()
  const pathname = usePathname()
  const tenant = useOptionalTenant()?.tenant

  const prefilledBuyer = user
    ? {
        email: user.email,
        firstName: user.first_name ?? "",
        lastName: user.last_name ?? "",
      }
    : undefined

  if (isLoading) {
    return <Loader />
  }

  // The runtime endpoint returns 401 for flows restricted to signed-in
  // attendees (e.g. upsale flows). The link is valid; the visitor just needs
  // to sign in, so send them to the auth flow and back to this checkout.
  if (error instanceof ApiError && error.status === 401) {
    const checkoutPath = `/checkout/${popupSlug}/${flowSlug}`
    return (
      <div className="flex min-h-screen items-center justify-center p-6">
        <div className="rounded-2xl border bg-card p-8 text-center shadow-sm">
          <h1 className="text-2xl font-semibold">
            {t("openCheckout.sign_in_required_title")}
          </h1>
          <p className="mt-2 text-sm text-muted-foreground">
            {t("openCheckout.sign_in_required_description")}
          </p>
          <Button asChild className="mt-6">
            <Link href={getAuthRedirectPath(checkoutPath)}>
              {t("openCheckout.sign_in_required_cta")}
            </Link>
          </Button>
        </div>
      </div>
    )
  }

  if (isError || !runtime) {
    return (
      <div className="flex min-h-screen items-center justify-center p-6">
        <div className="rounded-2xl border bg-card p-8 text-center shadow-sm">
          <h1 className="text-2xl font-semibold">
            {t("openCheckout.unavailable_title")}
          </h1>
          <p className="mt-2 text-sm text-muted-foreground">
            {t("openCheckout.unavailable_description")}
          </p>
        </div>
      </div>
    )
  }

  // An application flow's buyer pays through their application, and this
  // page only knows how to submit an anonymous purchase — sending them
  // down that path would create a second, unlinked payment. The backend
  // now serves these flows to the people they accepted
  // (sdd/sales-flows-rediseno), so the link works; the purchase itself
  // still belongs to the portal page that loads their attendees and
  // credit. Sending them there is the whole of what the URL owed them.
  if (runtime.flow_type === "application") {
    return (
      <ApplicationCheckoutRedirect
        popupSlug={popupSlug}
        flowId={runtime.selected_flow.id}
        returnContext={returnContext}
      />
    )
  }

  // Upsales are entered from the authenticated portal shop, not through a
  // standalone checkout URL. Keep the shop's embedded checkout in place while
  // redirecting direct /checkout/{popup}/{flow} visits into that portal path.
  if (runtime.flow_type === "upsale" && pathname.startsWith("/checkout/")) {
    return (
      <UpsaleCheckoutRedirect
        popupSlug={popupSlug}
        flowSlug={runtime.selected_flow.slug}
      />
    )
  }

  const checkoutConfig = runtime.checkout_config
  // A missing `visible_in_portal` hides the link rather than showing one that
  // lands on a portal without this gathering.
  const portalBackHref = resolvePortalBackHref({
    pathname,
    popupSlug,
    visibleInPortal: runtime.popup.visible_in_portal,
    tenant,
  })

  return (
    <ThemeProvider
      config={runtime.theme_config as ThemeConfig | null}
      scope="local"
      resolved
    >
      <CheckoutShell popup={runtime.popup}>
        {/* Sales on this way in are held as "coming soon": the organiser's
            message instead of products. Every purchase path refuses too. */}
        {checkoutConfig?.ticket_sales_status === "coming_soon" ? (
          <TicketSalesComingSoon
            title={checkoutConfig.coming_soon_title}
            message={checkoutConfig.coming_soon_message}
          />
        ) : (
          <OpenCheckoutRuntime
            runtime={runtime}
            popupSlug={popupSlug}
            flowSlug={runtime.selected_flow.slug}
            prefilledBuyer={prefilledBuyer}
            showQuoteStatus={showQuoteStatus}
            returnContext={returnContext}
            portalBackHref={portalBackHref}
          />
        )}
      </CheckoutShell>
    </ThemeProvider>
  )
}
