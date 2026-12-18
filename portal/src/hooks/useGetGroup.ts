import { useQuery, useQueryClient } from "@tanstack/react-query"
import { ApiError, GroupsService, type MyGroupWithMembers } from "@/client"
import { invalidateMyGroups } from "@/lib/group-invalidation"
import { queryKeys } from "@/lib/query-keys"

interface UseGetGroupResult {
  group: MyGroupWithMembers | null
  loading: boolean
  error: string | null
  refetch: () => Promise<void>
}

const useGetGroup = (groupId: string | null): UseGetGroupResult => {
  const queryClient = useQueryClient()
  const query = useQuery<MyGroupWithMembers>({
    queryKey: queryKeys.groups.detail(groupId ?? ""),
    queryFn: async () => {
      const result = await GroupsService.getMyGroup({ groupId: groupId! })
      return result
    },
    enabled: !!groupId,
    // Not a member (403) or no such group (404) won't change on retry:
    // retrying only held the page on a spinner for several seconds.
    retry: (failureCount, error) => {
      if (
        error instanceof ApiError &&
        (error.status === 401 || error.status === 403 || error.status === 404)
      ) {
        return false
      }
      return failureCount < 3
    },
  })

  return {
    group: query.data ?? null,
    loading: query.isLoading,
    error: query.error?.message ?? null,
    // Called after the group is edited. The person's group list carries the
    // same record (name, welcome message), so it is refreshed too.
    refetch: async () => {
      void invalidateMyGroups(queryClient)
      await query.refetch()
    },
  }
}

export default useGetGroup
