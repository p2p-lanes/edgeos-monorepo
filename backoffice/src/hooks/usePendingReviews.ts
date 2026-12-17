import { useQuery } from "@tanstack/react-query"

import { ApplicationReviewsService } from "@/client"
import { useWorkspace } from "@/contexts/WorkspaceContext"
import useAuth from "@/hooks/useAuth"

/** Reviews the dashboard lists under "Recent Activity". */
const PREVIEW_LIMIT = 5

/**
 * The current user's pending reviews for the selected gathering: the first
 * few, plus the total in `paging.total`. The sidebar badge, the dashboard's
 * "Needs Attention" count and its recent activity list all read this one
 * query, so they share a single request instead of asking for the same
 * queue with different limits.
 */
export function usePendingReviews({
  enabled,
  staleTime,
  refetchInterval,
}: {
  enabled: boolean
  staleTime?: number
  refetchInterval?: number
}) {
  const { selectedPopupId, selectedTenantId } = useWorkspace()
  const { isSuperadmin } = useAuth()

  return useQuery({
    queryKey: ["pending-reviews-summary", selectedPopupId],
    queryFn: () =>
      ApplicationReviewsService.listPendingReviews({
        popupId: selectedPopupId ?? undefined,
        skip: 0,
        limit: PREVIEW_LIMIT,
        xTenantId: isSuperadmin ? selectedTenantId : undefined,
      }),
    enabled,
    staleTime,
    refetchInterval,
  })
}
