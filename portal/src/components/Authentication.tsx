"use client"

import { useQueryClient } from "@tanstack/react-query"
import { useParams, useRouter } from "next/navigation"
import { type ReactNode, useEffect } from "react"
import { myGroupsQueryOptions } from "@/components/Sidebar/hooks/useGetGroups"
import { Loader } from "@/components/ui/Loader"
import useAuth from "@/hooks/useAuth"
import { myApplicationsQueryOptions } from "@/hooks/useGetApplications"
import { portalPopupsQueryOptions } from "@/hooks/useGetPopups"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { portalPrimarySalesFlowQueryOptions } from "@/hooks/usePortalPrimarySalesFlow"
import { getAuthRedirectPath } from "@/lib/safe-return-to"

const Authentication = ({ children }: { children: ReactNode }) => {
  const { user, isUserLoading } = useAuth()
  const hasToken = useIsAuthenticated()
  const queryClient = useQueryClient()
  const router = useRouter()
  const params = useParams<{ popupSlug?: string }>()
  const popupSlug =
    typeof params?.popupSlug === "string" ? params.popupSlug : undefined

  // The portal renders only once /humans/me confirms the session, but the
  // providers' first queries need only the token (or, for the primary flow,
  // the popup slug), not the person. Start them alongside /humans/me so the
  // page does not pay one extra round trip after it. The cache dedupes them
  // with the providers' own queries, and a rejected token is handled as
  // before: the 401 sends the visitor to the login page.
  useEffect(() => {
    if (!hasToken) return
    void queryClient.prefetchQuery(portalPopupsQueryOptions())
    void queryClient.prefetchQuery(myApplicationsQueryOptions())
    void queryClient.prefetchQuery(myGroupsQueryOptions())
    if (popupSlug) {
      void queryClient.prefetchQuery(
        portalPrimarySalesFlowQueryOptions(popupSlug),
      )
    }
  }, [hasToken, popupSlug, queryClient])

  // Without a stored token the page is never shown, even if a profile is
  // still cached (for example right after another tab signed out).
  const signedOut = !hasToken || (!isUserLoading && !user)
  useEffect(() => {
    if (signedOut) {
      const returnTo = `${window.location.pathname}${window.location.search}${window.location.hash}`
      router.replace(getAuthRedirectPath(returnTo))
    }
  }, [signedOut, router])

  if (!hasToken || isUserLoading || !user) return <Loader fullScreen />

  return children
}

export default Authentication
