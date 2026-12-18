import { queryOptions, useQuery } from "@tanstack/react-query"
import { ApplicationsService } from "@/client"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { queryKeys } from "@/lib/query-keys"
import { staleTimes } from "@/lib/query-stale-times"

/** The person's applications. Needs only the session token. */
export const myApplicationsQueryOptions = () =>
  queryOptions({
    queryKey: queryKeys.applications.mine(),
    queryFn: async () => {
      const result = await ApplicationsService.listMyApplications()
      return result.results
    },
    // Submitting, joining a group and paying update or invalidate it.
    staleTime: staleTimes.applications,
  })

export function useApplicationsQuery() {
  const isAuthenticated = useIsAuthenticated()
  return useQuery({
    ...myApplicationsQueryOptions(),
    enabled: isAuthenticated,
  })
}

export default useApplicationsQuery
