"use client"

import { ArrowLeft } from "lucide-react"
import Link from "next/link"
import { useTranslation } from "react-i18next"
import { cn } from "@/lib/utils"

/**
 * The quiet way back from a standalone checkout
 * (`/checkout/{popup}/{flow}`) to the gathering's portal. It is only ever
 * handed an href when that portal exists for the buyer (see
 * `resolvePortalBackHref`), so it never renders a dead link. Below `sm` it is
 * icon-only, so the step pills keep the row on a phone.
 */
export function CheckoutBackToPortalLink({
  href,
  className,
}: {
  href: string
  className?: string
}) {
  const { t } = useTranslation()
  const label = t("checkout.back_to_portal")

  return (
    <Link
      href={href}
      data-edgeos-part="checkout-back"
      aria-label={label}
      title={label}
      className={cn(
        "inline-flex h-7 shrink-0 items-center gap-1 rounded-lg px-1.5 text-xs font-medium whitespace-nowrap opacity-80 transition-opacity hover:opacity-100 focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        className,
      )}
    >
      <ArrowLeft className="size-3.5 shrink-0" aria-hidden />
      <span className="hidden sm:inline">{label}</span>
    </Link>
  )
}

/**
 * Where a standalone checkout's back link should go, or null when it must not
 * render. The portal is only a real destination when:
 *  - the checkout is not already embedded in the portal (`/portal/...` keeps
 *    the sidebar as its way back);
 *  - the tenant is resolved and runs a portal at all (`landing_mode:
 *    "checkout"` tenants redirect every portal route to checkout; while the
 *    tenant is still loading we cannot tell, so the link waits rather than
 *    flash a dead end);
 *  - the gathering is listed there (`visible_in_portal`). Anything other than
 *    an explicit `true` hides the link: a missing field is not a promise.
 */
export function resolvePortalBackHref({
  pathname,
  popupSlug,
  visibleInPortal,
  tenant,
}: {
  pathname: string | null | undefined
  popupSlug: string
  visibleInPortal: boolean | null | undefined
  tenant: { landing_mode?: string | null } | null | undefined
}): string | null {
  if (!pathname || pathname === "/portal" || pathname.startsWith("/portal/"))
    return null
  if (!tenant || tenant.landing_mode === "checkout") return null
  if (visibleInPortal !== true) return null
  return `/portal/${encodeURIComponent(popupSlug)}`
}
