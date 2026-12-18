import { queryOptions, useQuery } from "@tanstack/react-query"
import { GroupsService } from "@/client"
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
