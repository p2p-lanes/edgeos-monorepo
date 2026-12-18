"use client"

import { useQueryClient } from "@tanstack/react-query"
import { useRouter } from "next/navigation"
import { useCallback, useRef } from "react"
import { prefetchPortalRouteData } from "@/hooks/portalRoutePrefetch"
import { useCityProvider } from "@/providers/cityProvider"

/** Portal routes that belong to no popup (siblings of `[popupSlug]`). */
const NON_POPUP_ROUTES = new Set(["profile", "agentic-access"])

/**
 * Whether the sidebar may prefetch `path`: a page of the popup in use, or a
 * portal page that belongs to no popup. Never another popup's pages, other
 * sections of the site, or another origin.
 */
export function isPrefetchablePortalPath(
  path: string,
  popupSlug: string | null | undefined,
): boolean {
  if (!path.startsWith("/") || path.startsWith("//")) return false
  let pathname: string
  try {
    const url = new URL(path, "http://portal.invalid")
    if (url.origin !== "http://portal.invalid") return false
    pathname = url.pathname
  } catch {
    return false
  }
  const [root, segment] = pathname.split("/").filter(Boolean)
  if (root !== "portal" || !segment) return false
  if (NON_POPUP_ROUTES.has(segment)) return true
  return popupSlug != null && segment === encodeURIComponent(popupSlug)
}

/**
 * Prefetching for sidebar destinations. Navigation there uses
 * `router.push`, so Next's automatic `<Link>` prefetching does not apply.
 *
 * Only the popup in use and portal pages outside any popup are prefetched.
 *
 * - `prefetchRoute`: for an item on screen. Fetches the route (down to its
 *   loading state) once per path while the sidebar is mounted.
 * - `prefetchIntent`: on hover, focus or touch. Asks for the route again
 *   (Next skips it while still cached) and warms the data the page loads
 *   first, scoped to the popup in use.
 */
export function usePortalRoutePrefetch() {
  const router = useRouter()
  const queryClient = useQueryClient()
  const city = useCityProvider().getCity()
  const prefetched = useRef(new Set<string>())
  const popupId = city?.id
  const popupSlug = city?.slug

  const prefetchRoute = useCallback(
    (path: string) => {
      if (!isPrefetchablePortalPath(path, popupSlug)) return
      if (prefetched.current.has(path)) return
      prefetched.current.add(path)
      router.prefetch(path)
    },
    [router, popupSlug],
  )

  const prefetchIntent = useCallback(
    (path: string) => {
      if (!isPrefetchablePortalPath(path, popupSlug)) return
      router.prefetch(path)
      if (popupId && popupSlug) {
        void prefetchPortalRouteData(queryClient, path, {
          id: popupId,
          slug: popupSlug,
        })
      }
    },
    [router, queryClient, popupId, popupSlug],
  )

  return { prefetchRoute, prefetchIntent }
}
