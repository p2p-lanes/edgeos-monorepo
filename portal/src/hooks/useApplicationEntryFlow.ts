"use client"

import { type QueryClient, queryOptions, useQuery } from "@tanstack/react-query"
import { ApiError, SalesFlowsService } from "@/client"
import { applicationSchemaQueryOptions } from "@/hooks/useApplicationSchema"
import { portalSalesFlowsQueryOptions } from "@/hooks/usePortalSalesFlows"
import { queryKeys } from "@/lib/query-keys"
import { staleTimes } from "@/lib/query-stale-times"

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/**
 * The flow id an entry identifier names, when it is known before the entry
 * gate answers: a flow from the cached discovery list (by id or slug), or an
 * identifier that already is an id. Never fetches.
 */
export function knownApplicationFlowId(
  client: QueryClient,
  popupId: string,
  identifier: string,
): string | null {
  const listed = client.getQueryData(
    portalSalesFlowsQueryOptions(popupId).queryKey,
  )
  const match = listed?.find(
    (flow) => flow.id === identifier || flow.slug === identifier,
  )
  if (match) return match.id
  return UUID_PATTERN.test(identifier) ? identifier : null
}

/** Resolve an explicit entry separately from the portal's discovery list. */
export const applicationEntryFlowQueryOptions = (
  popupId: string,
  identifier: string | null,
) =>
  queryOptions({
    queryKey: queryKeys.salesFlows.applicationEntry(popupId, identifier),
    queryFn: async ({ client }) => {
      try {
        let entryIdentifier = identifier
        if (!entryIdentifier) {
          // The overview and the sidebar have usually loaded the discovery
          // list already: reuse that cache entry instead of asking again.
          // Retries stay with this query, as before.
          const results = await client.fetchQuery({
            ...portalSalesFlowsQueryOptions(popupId),
            retry: false,
          })
          if (results.length !== 1) return null
          entryIdentifier = results[0].id
        }
        // The form schema needs only the flow id. When it is already known,
        // start it alongside the gate check instead of after it. A gate that
        // says no costs one unused request; the page never shows it.
        const flowId = knownApplicationFlowId(client, popupId, entryIdentifier)
        if (flowId) {
          void client.prefetchQuery(
            applicationSchemaQueryOptions(popupId, flowId),
          )
        }
        return await SalesFlowsService.resolvePortalApplicationFlow({
          popupId,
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
    // Recheck entry gates when reopening a link, including a recently closed
    // flow, but reuse a prefetch made on intent (see prefetchApplicationPage).
    staleTime: staleTimes.entryGate,
  })

export function useApplicationEntryFlow(
  popupId: string | undefined,
  identifier: string | null,
) {
  return useQuery({
    ...applicationEntryFlowQueryOptions(popupId ?? "", identifier),
    enabled: !!popupId,
  })
}
