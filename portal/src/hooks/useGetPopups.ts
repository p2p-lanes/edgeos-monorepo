import { keepPreviousData, queryOptions, useQuery } from "@tanstack/react-query"
import { useParams, usePathname, useRouter } from "next/navigation"
import { useEffect } from "react"
import { type PopupPublic, PopupsService } from "@/client"
import { visiblePortalPopups } from "@/hooks/portalPopupList"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { useRequestLanguage } from "@/hooks/useRequestLanguage"
import { queryKeys } from "@/lib/query-keys"
import { staleTimes } from "@/lib/query-stale-times"

const getPopupStartTime = (popup: PopupPublic) => {
  if (!popup.start_date) return Number.POSITIVE_INFINITY

  const startTime = new Date(popup.start_date).getTime()
  return Number.isNaN(startTime) ? Number.POSITIVE_INFINITY : startTime
}

const sortPopupsByUpcomingDate = (popups: PopupPublic[]) => {
  return [...popups].sort((a, b) => {
    const dateDifference = getPopupStartTime(a) - getPopupStartTime(b)

    if (dateDifference !== 0) {
      return dateDifference
    }

    return a.name.localeCompare(b.name)
  })
}

/**
 * The popups the person can see. Needs only the session token.
 *
 * `language` is the language the list is requested in (see
 * `resolveRequestLanguage`): popups are translated server-side, so it is sent
 * explicitly and is part of the key.
 */
export const portalPopupsQueryOptions = (language: string | null) =>
  queryOptions({
    queryKey: queryKeys.popups.portal(language),
    queryFn: async () => {
      const result = await PopupsService.listPortalPopups(
        language ? { acceptLanguage: language } : {},
      )
      return visiblePortalPopups(result)
    },
    // Popups are edited from the backoffice, not during a portal session.
    staleTime: staleTimes.session,
    // A language switch keeps the current list on screen while the
    // translated one loads, instead of emptying every popup-scoped screen.
    placeholderData: keepPreviousData,
  })

/** Authenticated query — uses HumanTenantSession (RLS-scoped) on the backend. */
export function usePopupsQuery(enabled = true) {
  const isAuthenticated = useIsAuthenticated()
  const language = useRequestLanguage()
  return useQuery({
    ...portalPopupsQueryOptions(language),
    enabled: enabled && isAuthenticated,
  })
}

/** Public query — uses X-Tenant-Id header, no auth required. */
export function usePublicPopupsQuery(enabled = true) {
  const language = useRequestLanguage()
  return useQuery({
    queryKey: queryKeys.popups.public(language),
    queryFn: async () => {
      const tenantId = localStorage.getItem("portal_tenant_id") ?? ""
      const result = await PopupsService.listPublicPopups({
        xTenantId: tenantId,
      })
      return sortPopupsByUpcomingDate(result)
    },
    enabled,
    placeholderData: keepPreviousData,
  })
}

export function usePopupsRedirect() {
  const { data: popups = [] } = usePopupsQuery()
  const router = useRouter()
  const { popupSlug } = useParams()
  const pathname = usePathname()

  useEffect(() => {
    if (popups.length === 0) return
    if (pathname === "/portal/profile") return

    const findCity = (slug?: string) =>
      popups.find((city) => (slug ? city.slug === slug : true))

    if (!popupSlug || !findCity(popupSlug as string)) {
      const selectedCity = findCity()
      if (selectedCity) router.push(`/portal/${selectedCity.slug}`)
    }
  }, [popups, popupSlug, pathname, router])
}

export default usePopupsQuery
