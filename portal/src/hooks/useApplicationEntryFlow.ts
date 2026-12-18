"use client"

import { type QueryClient, queryOptions, useQuery } from "@tanstack/react-query"
import { ApiError, SalesFlowsService } from "@/client"
import { applicationSchemaQueryOptions } from "@/hooks/useApplicationSchema"
import { portalSalesFlowsQueryOptions } from "@/hooks/usePortalSalesFlows"
import { resolveRequestLanguage } from "@/lib/language-storage"
import { queryKeys } from "@/lib/query-keys"

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** The gate refused the entry (closed, not for this person, unknown). */
function isGateRefusal(error: unknown): boolean {
  return (
    error instanceof ApiError && (error.status === 403 || error.status === 404)
  )
}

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

/** Ask the entry gate about one identifier; a refusal is `null`. */
async function resolveEntry(
  client: QueryClient,
  popupId: string,
  identifier: string,
) {
  // The form schema needs only the flow id. When it is already known, start
  // it alongside the gate check instead of after it. A gate that says no
  // costs one unused request; the page never shows that schema.
  const flowId = knownApplicationFlowId(client, popupId, identifier)
  if (flowId) {
    void client.prefetchQuery(
      applicationSchemaQueryOptions(popupId, flowId, resolveRequestLanguage()),
    )
  }
  try {
    return await SalesFlowsService.resolvePortalApplicationFlow({
      popupId,
      identifier,
    })
  } catch (error) {
    if (isGateRefusal(error)) return null
    throw error
  }
}

/**
 * The default entry: the single portal-listed flow, if there is exactly one.
 * The overview usually cached the list already, and it is reused. A cached
 * list never gets the last word on "no way in": when it shows none, several,
 * or a flow the gate now refuses, it is fetched again before concluding.
 */
async function resolveDefaultEntry(client: QueryClient, popupId: string) {
  const discovery = portalSalesFlowsQueryOptions(popupId)
  const updatedAt = () =>
    client.getQueryState(discovery.queryKey)?.dataUpdatedAt
  const cachedAt = updatedAt()
  // Retries stay with the entry query, as before.
  let listed = await client.fetchQuery({ ...discovery, retry: false })
  let fromCache = cachedAt !== undefined && cachedAt === updatedAt()
  const revalidate = async () => {
    fromCache = false
    return client.fetchQuery({ ...discovery, staleTime: 0, retry: false })
  }

  if (listed.length !== 1 && fromCache) listed = await revalidate()
  if (listed.length !== 1) return null

  const entry = await resolveEntry(client, popupId, listed[0].id)
  if (entry || !fromCache) return entry

  const refusedId = listed[0].id
  listed = await revalidate()
  if (listed.length !== 1 || listed[0].id === refusedId) return null
  return resolveEntry(client, popupId, listed[0].id)
}

/**
 * Resolve an explicit entry separately from the portal's discovery list.
 *
 * Always stale: the page checks the gate every time it opens (including a
 * flow closed a moment ago) and waits for that answer before showing the
 * form. A request still in flight when it opens (an intent prefetch) is that
 * answer; nothing older is.
 */
export const applicationEntryFlowQueryOptions = (
  popupId: string,
  identifier: string | null,
) =>
  queryOptions({
    queryKey: queryKeys.salesFlows.applicationEntry(popupId, identifier),
    queryFn: async ({ client }) => {
      try {
        return identifier
          ? await resolveEntry(client, popupId, identifier)
          : await resolveDefaultEntry(client, popupId)
      } catch (error) {
        if (isGateRefusal(error)) return null
        throw error
      }
    },
    staleTime: 0,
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
