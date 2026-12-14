import { type NextRequest, NextResponse } from "next/server"
import type { TenantPublic } from "./client"
import { resolveCheckoutAliasRedirect } from "./lib/checkout-alias"
import { lookupTenantByDomain } from "./lib/tenant-lookup"
import { resolveHostname } from "./lib/tenant-resolution"

export async function proxy(request: NextRequest): Promise<NextResponse> {
  const host = request.headers.get("host") ?? ""

  // Popup checkout alias (/checkout/{popupSlug}): answer with a real 307 to
  // the primary flow instead of streaming a page that redirects. Only this
  // exact path shape does the extra lookup; anything unresolved falls
  // through to the alias page, which renders the 404.
  const aliasRedirect = await resolveCheckoutAliasRedirect(
    request.nextUrl,
    host,
  )
  if (aliasRedirect) {
    return NextResponse.redirect(aliasRedirect, 307)
  }

  const { isCustomDomain } = resolveHostname(host)

  // Subdomain path: no API call needed — slug is resolved in layout/provider.
  if (!isCustomDomain) {
    return NextResponse.next()
  }

  // Custom domain path: resolve tenant via backend. The lookup is cached in
  // memory per normalized host (see lib/tenant-lookup), so navigations and
  // RSC prefetches don't each cost a backend round trip.
  let tenantData: TenantPublic | null = null

  try {
    tenantData = await lookupTenantByDomain(host)
  } catch {
    // Backend unreachable — pass through, TenantProvider handles the error state.
    return NextResponse.next()
  }

  if (!tenantData) {
    // Pass through — TenantProvider renders "Site not available" page.
    return NextResponse.next()
  }

  // Forward tenant info to downstream SSR via request headers.
  const requestHeaders = new Headers(request.headers)
  requestHeaders.set("x-tenant-id", tenantData.id)
  requestHeaders.set("x-tenant-slug", tenantData.slug)
  requestHeaders.set("x-custom-domain", "true")
  requestHeaders.set("x-landing-mode", tenantData.landing_mode ?? "portal")
  if (tenantData.active_popup_slug != null) {
    requestHeaders.set("x-active-popup-slug", tenantData.active_popup_slug)
  }

  // Rewrite decision: only trigger on the two exact path shapes that need
  // transparent URL substitution. All other paths fall through unchanged.
  const pathname = request.nextUrl.pathname

  if (tenantData.landing_mode === "checkout") {
    if (tenantData.active_popup_slug != null) {
      const slug = tenantData.active_popup_slug

      if (pathname === "/") {
        // Carry the query across the rewrite: `new URL(path, base)` resets the
        // search, so an unqualified path silently drops ?lang=/?utm_*. Losing
        // ?lang here strips the language before SSR or the client can read it
        // and the checkout falls back to the popup default_language.
        const rewriteUrl = new URL(
          `/checkout/${slug}/checkout${request.nextUrl.search}`,
          request.url,
        )
        return NextResponse.rewrite(rewriteUrl, {
          request: { headers: requestHeaders },
        })
      }

      if (pathname === "/thank-you") {
        const rewriteUrl = new URL(
          `/checkout/${slug}/thank-you${request.nextUrl.search}`,
          request.url,
        )
        return NextResponse.rewrite(rewriteUrl, {
          request: { headers: requestHeaders },
        })
      }
    } else {
      // No active popup — show Coming Soon page.
      if (pathname === "/") {
        const rewriteUrl = new URL(
          `/coming-soon${request.nextUrl.search}`,
          request.url,
        )
        return NextResponse.rewrite(rewriteUrl, {
          request: { headers: requestHeaders },
        })
      }
    }
  }

  return NextResponse.next({
    request: {
      headers: requestHeaders,
    },
  })
}

export const config = {
  matcher: [
    /*
     * Match all request paths except:
     * - _next/static  (static files)
     * - _next/image   (image optimisation)
     * - favicon.ico, icon.png, robots.txt
     * - Common static asset extensions
     */
    "/((?!_next/static|_next/image|favicon\\.ico|icon\\.png|robots\\.txt|.*\\.(?:svg|png|jpg|jpeg|gif|webp|woff|woff2|ttf|otf|ico)$).*)",
  ],
}
