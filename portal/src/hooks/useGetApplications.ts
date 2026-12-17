import { queryOptions, useQuery } from "@tanstack/react-query"
import { ApplicationsService } from "@/client"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { queryKeys } from "@/lib/query-keys"

/** The person's applications. Needs only the session token. */
export const myApplicationsQueryOptions = () =>
  queryOptions({
    queryKey: queryKeys.applications.mine(),
    queryFn: async () => {
      const result = await ApplicationsService.listMyApplications()
      return result.results
    },
  })

export function useApplicationsQuery() {
  const isAuthenticated = useIsAuthenticated()
  return useQuery({
    ...myApplicationsQueryOptions(),
    enabled: isAuthenticated,
  })
}

export default useApplicationsQuery
