"use client"

import { queryOptions, useQuery } from "@tanstack/react-query"
import type { SalesFlowPortalPublic } from "@/client"
import { SalesFlowsService } from "@/client"
import { queryKeys } from "@/lib/query-keys"

/**
 * The portal listing's query, shared by the hook below and by prefetches so
 * both read and write the same cache entry.
 */
export const portalSalesFlowsQueryOptions = (popupId: string) =>
  queryOptions<SalesFlowPortalPublic[]>({
    queryKey: queryKeys.salesFlows.portal(popupId),
    queryFn: async () => {
      const result = await SalesFlowsService.listPortalSalesFlows({
        popupId,
      })
      return result.results
    },
    staleTime: 5 * 60 * 1000,
  })

/**
 * Portal-listed application flows for a popup (sdd/sales-flows G0, task
 * 9.4). Backs discovery on the gathering overview.
 * `direct_url_only` flows and non-application flows never appear
 * (backend-filtered).
 */
export function usePortalSalesFlows(popupId: string | undefined) {
  return useQuery({
    ...portalSalesFlowsQueryOptions(popupId ?? ""),
    enabled: !!popupId,
  })
}
