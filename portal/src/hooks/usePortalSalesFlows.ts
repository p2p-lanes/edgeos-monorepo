"use client"

import { queryOptions, useQuery } from "@tanstack/react-query"
import { SalesFlowsService } from "@/client"
import { queryKeys } from "@/lib/query-keys"
import { staleTimes } from "@/lib/query-stale-times"

/**
 * Portal-listed application flows for a popup (sdd/sales-flows G0, task
 * 9.4). Backs discovery on the gathering overview, the sidebar and the
 * application page's default entry, which all share this cache entry.
 * `direct_url_only` flows and non-application flows never appear
 * (backend-filtered).
 */
export const portalSalesFlowsQueryOptions = (popupId: string) =>
  queryOptions({
    queryKey: queryKeys.salesFlows.portal(popupId),
    queryFn: async () => {
      const result = await SalesFlowsService.listPortalSalesFlows({ popupId })
      return result.results
    },
    staleTime: staleTimes.session,
  })

export function usePortalSalesFlows(popupId: string | undefined) {
  return useQuery({
    ...portalSalesFlowsQueryOptions(popupId ?? ""),
    enabled: !!popupId,
  })
}
