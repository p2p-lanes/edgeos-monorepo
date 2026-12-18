import { queryOptions, useQuery } from "@tanstack/react-query"
import { useMemo } from "react"
import { GroupsService, type MyGroupPublic } from "@/client"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { queryKeys } from "@/lib/query-keys"
import { staleTimes } from "@/lib/query-stale-times"

/** The person's groups. Needs only the session token. */
export const myGroupsQueryOptions = () =>
  queryOptions({
    queryKey: queryKeys.groups.mine(),
    queryFn: async () => {
      const result = await GroupsService.listMyGroups()
      return result.results
    },
    // Group edits and application submits invalidate it.
    staleTime: staleTimes.session,
  })

export function useGroupsQuery() {
  const isAuthenticated = useIsAuthenticated()
  return useQuery({
    ...myGroupsQueryOptions(),
    enabled: isAuthenticated,
  })
}

export default useGroupsQuery

/**
 * The person's groups for one popup. Empty while the groups are loading, so
 * callers can treat "no groups yet" and "no groups" the same way and avoid
 * rendering empty containers.
 */
export function usePopupGroups(
  popupId: string | null | undefined,
): MyGroupPublic[] {
  const { data } = useGroupsQuery()
  return useMemo(
    () =>
      popupId ? (data ?? []).filter((group) => group.popup_id === popupId) : [],
    [data, popupId],
  )
}
