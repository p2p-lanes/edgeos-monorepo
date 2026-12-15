/**
 * The popup checkout alias `/checkout/{popupSlug}` (the URL people share)
 * redirects to the popup's primary checkout flow.
 *
 * The proxy answers it with a plain HTTP 307 before any HTML is sent. The
 * alias page keeps the same logic as the fallback (and renders the 404 page
 * when there is no tenant or no primary flow): a redirect() from the page
 * happens after the root shell has streamed, so the browser has to load and
 * hydrate a page only to be sent elsewhere.
 */

import { fetchPrimaryCheckoutFlowSlug } from "@/lib/checkout-primary"
import { resolveTenantForHost } from "@/lib/tenant-lookup"

/** Static routes under /checkout that take precedence over [popupSlug]. */
const STATIC_CHECKOUT_ROUTES = new Set(["success"])

const ALIAS_PATH = /^\/checkout\/([^/]+)$/

/** The popup slug when `pathname` is exactly a checkout alias, else null. */
export function matchCheckoutAlias(pathname: string): string | null {
  const segment = ALIAS_PATH.exec(pathname)?.[1]
  if (!segment) return null
  let popupSlug: string
  try {
    popupSlug = decodeURIComponent(segment)
  } catch {
    return null
  }
  if (!popupSlug || STATIC_CHECKOUT_ROUTES.has(popupSlug)) return null
  return popupSlug
}

/**
 * Where the alias at `url` should redirect for this host, or null when it
 * can't be resolved here (no tenant, no primary flow, backend error). The
 * query string is kept as is.
 */
export async function resolveCheckoutAliasRedirect(
  url: URL,
  host: string,
): Promise<URL | null> {
  const popupSlug = matchCheckoutAlias(url.pathname)
  if (!popupSlug) return null

  let tenantId: string | undefined
  try {
    tenantId = (await resolveTenantForHost(host))?.id
  } catch {
    return null
  }
  if (!tenantId) return null

  // Not cached: the backend's `is_default` flow is the authority.
  const flowSlug = await fetchPrimaryCheckoutFlowSlug(popupSlug, tenantId)
  if (!flowSlug) return null

  const destination = new URL(url)
  destination.pathname = `/checkout/${encodeURIComponent(popupSlug)}/${encodeURIComponent(flowSlug)}`
  return destination
}
