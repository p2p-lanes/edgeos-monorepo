"use client"

import { useQuery, useQueryClient } from "@tanstack/react-query"
import { ApiError, SalesFlowsService } from "@/client"
import { applicationSchemaQueryOptions } from "@/hooks/useApplicationSchema"
import { queryKeys } from "@/lib/query-keys"

const FLOW_ID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** Resolve an explicit entry separately from the portal's discovery list. */
export function useApplicationEntryFlow(
  popupId: string | undefined,
  identifier: string | null,
) {
  const queryClient = useQueryClient()
  return useQuery({
    queryKey: queryKeys.salesFlows.applicationEntry(popupId ?? "", identifier),
    queryFn: async () => {
      try {
        let entryIdentifier = identifier
        if (!entryIdentifier) {
          const { results } = await SalesFlowsService.listPortalSalesFlows({
            popupId: popupId!,
          })
          if (results.length !== 1) return null
          entryIdentifier = results[0].id
        }
        // The schema depends only on the flow id, not on the gate's answer:
        // start it now, with the exact query the page reads, so it runs in
        // parallel with the gate. A slug is resolved by the gate, so it
        // waits. The page still renders nothing from it until the gate has
        // resolved.
        if (FLOW_ID.test(entryIdentifier)) {
          void queryClient.prefetchQuery(
            applicationSchemaQueryOptions(popupId!, entryIdentifier),
          )
        }
        return await SalesFlowsService.resolvePortalApplicationFlow({
          popupId: popupId!,
          identifier: entryIdentifier,
        })
      } catch (error) {
        if (
          error instanceof ApiError &&
          (error.status === 403 || error.status === 404)
        ) {
          return null
        }
        throw error
      }
    },
    enabled: !!popupId,
    // Recheck entry gates when reopening a link, including a recently closed flow.
    staleTime: 0,
  })
}
