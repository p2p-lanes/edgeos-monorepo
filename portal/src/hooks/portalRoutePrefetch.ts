import type { QueryClient } from "@tanstack/react-query"
import { applicationEntryFlowQueryOptions } from "@/hooks/useApplicationEntryFlow"
import { applicationSchemaQueryOptions } from "@/hooks/useApplicationSchema"
import { myApplicationsQueryOptions } from "@/hooks/useGetApplications"
import { humanPaymentsQueryOptions } from "@/hooks/useHumanPaymentsQuery"
import { resolveRequestLanguage } from "@/lib/language-storage"
import { staleTimes } from "@/lib/query-stale-times"

/**
 * Warm what `/portal/[popupSlug]/application` waits for, with the page's own
 * query options, so opening it reads the cache. Call it on intent (hover,
 * focus, touch of a link that leads there), not on every render: queries
 * that are still fresh are not requested again.
 *
 * @param identifier The `flow` the link carries, or null for the default
 *   entry, exactly as the page will read it from the URL.
 */
export function prefetchApplicationPage(
  client: QueryClient,
  popupId: string,
  identifier: string | null = null,
): Promise<void> {
  const entry = applicationEntryFlowQueryOptions(popupId, identifier)
  const language = resolveRequestLanguage()
  return Promise.all([
    client.prefetchQuery(myApplicationsQueryOptions()),
    client
      .prefetchQuery({
        ...entry,
        // The page rechecks the gate when it opens unless this request is
        // still in flight. This only stops repeated hovers from asking again
        // within a few seconds; a refusal is never held back.
        staleTime: (query) =>
          query.state.data ? staleTimes.entryGatePrefetch : 0,
      })
      .then(() => {
        // The entry query starts the schema itself when it runs. When it did
        // not run (asked a moment ago), start the schema from its result.
        const flowId = client.getQueryData(entry.queryKey)?.id
        if (!flowId) return
        return client.prefetchQuery(
          applicationSchemaQueryOptions(popupId, flowId, language),
        )
      }),
  ]).then(() => undefined)
}

/**
 * Warm the first data a portal page waits for, for the pages whose loading
 * state is one request away. Other paths do nothing. `path` is the link as
 * the sidebar holds it, query string included.
 */
export function prefetchPortalRouteData(
  client: QueryClient,
  path: string,
  popup: { id: string; slug: string },
): Promise<void> {
  const url = new URL(path, "http://portal.invalid")
  const base = `/portal/${popup.slug}`
  if (url.pathname === `${base}/orders`) {
    return client.prefetchQuery(humanPaymentsQueryOptions(popup.id))
  }
  if (url.pathname === `${base}/application`) {
    return prefetchApplicationPage(
      client,
      popup.id,
      url.searchParams.get("flow"),
    )
  }
  return Promise.resolve()
}
