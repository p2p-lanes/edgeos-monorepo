"use client"

import { useQuery, useQueryClient } from "@tanstack/react-query"
import { ApiError, SalesFlowsService } from "@/client"
import {
  applicationEntryFlowId,
  startApplicationSchema,
} from "@/hooks/applicationEntryPrefetch"
import { portalSalesFlowsQueryOptions } from "@/hooks/usePortalSalesFlows"
import { queryKeys } from "@/lib/query-keys"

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
          // Same query as the gathering overview's listing, so a list it
          // already holds is reused under that query's own staleTime.
          const results = await queryClient.fetchQuery(
            portalSalesFlowsQueryOptions(popupId!),
          )
          if (results.length !== 1) return null
          entryIdentifier = results[0].id
        }
        // The schema does not depend on the gate's answer, only on the flow
        // id: start it now so both requests run in parallel. The page still
        // renders nothing from it until the gate has resolved.
        const schemaFlowId = identifier
          ? applicationEntryFlowId(identifier, null)
          : entryIdentifier
        if (schemaFlowId) {
          void startApplicationSchema(queryClient, popupId!, schemaFlowId)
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
