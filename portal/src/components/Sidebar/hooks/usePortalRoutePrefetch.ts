"use client"

import { useQueryClient } from "@tanstack/react-query"
import { useRouter } from "next/navigation"
import { useCallback, useRef } from "react"
import { prefetchPortalRouteData } from "@/hooks/portalRoutePrefetch"
import { useCityProvider } from "@/providers/cityProvider"

const isPortalPath = (path: string) =>
  path.startsWith("/") && !path.startsWith("//")

/**
 * Prefetching for sidebar destinations. Navigation there uses
 * `router.push`, so Next's automatic `<Link>` prefetching does not apply.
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
      if (!isPortalPath(path) || prefetched.current.has(path)) return
      prefetched.current.add(path)
      router.prefetch(path)
    },
    [router],
  )

  const prefetchIntent = useCallback(
    (path: string) => {
      if (!isPortalPath(path)) return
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
