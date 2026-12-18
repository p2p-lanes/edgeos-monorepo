import type { QueryClient } from "@tanstack/react-query"
import { applicationSchemaQueryOptions } from "@/hooks/useApplicationSchema"
import { portalSalesFlowsQueryOptions } from "@/hooks/usePortalSalesFlows"

const FLOW_ID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/**
 * The flow id the application page will load the form schema for, when it can
 * be known before the entry gate answers. Without a `flow` in the URL the page
 * enters through the only listed flow; with one, only an id names the flow
 * directly (a slug is resolved by the gate itself).
 */
export function applicationEntryFlowId(
  identifier: string | null,
  listed: readonly { id: string }[] | null | undefined,
): string | null {
  if (identifier) return FLOW_ID.test(identifier) ? identifier : null
  return listed?.length === 1 ? listed[0].id : null
}

/**
 * Start the form schema request with the exact query the page will read, so
 * it runs alongside the entry gate instead of after it. Errors stay in the
 * cache entry; the page decides what to render from the gate as before.
 */
export function startApplicationSchema(
  client: QueryClient,
  popupId: string,
  flowId: string,
): Promise<void> {
  return client.prefetchQuery(applicationSchemaQueryOptions(popupId, flowId))
}

/**
 * Warm what `/portal/[popupSlug]/application` (without a `flow`) reads: the
 * portal sales-flow list and the form schema of its only flow. The entry gate
 * is deliberately not prefetched: the page always checks it when it opens.
 * Both queries keep their own staleTime, so fresh entries are not requested
 * again.
 */
export async function prefetchApplicationEntry(
  client: QueryClient,
  popupId: string,
): Promise<void> {
  let listed: { id: string }[]
  try {
    listed = await client.fetchQuery(portalSalesFlowsQueryOptions(popupId))
  } catch {
    return
  }
  const flowId = applicationEntryFlowId(null, listed)
  if (flowId) await startApplicationSchema(client, popupId, flowId)
}
