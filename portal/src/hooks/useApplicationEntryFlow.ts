"use client"

import {
  type QueryClient,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { ApiError, SalesFlowsService } from "@/client"
import {
  applicationSchemaQueryOptions,
  requestApplicationSchema,
} from "@/hooks/useApplicationSchema"
import {
  resolveRequestLanguage,
  subscribeRequestLanguage,
} from "@/lib/language-storage"
import { queryKeys } from "@/lib/query-keys"
import type { ApplicationFormSchema } from "@/types/form-schema"

const FLOW_ID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/**
 * The form schema, requested next to the entry gate as a plain call rather
 * than a query: nothing reaches the query cache (or its global error
 * handling) unless `seed` decides so.
 */
function requestSchemaAlongsideGate(popupId: string, flowId: string) {
  const language = resolveRequestLanguage()
  let languageChanged = false
  const unsubscribe = subscribeRequestLanguage(() => {
    languageChanged = true
  })
  // A failure is dropped: the page's own schema query then fetches it,
  // owning errors, retries and 401 handling exactly as before.
  const response = requestApplicationSchema(popupId, flowId).then(
    (schema): ApplicationFormSchema | undefined => schema,
    () => undefined,
  )
  return {
    flowId,
    /**
     * Store the response under the schema query's own key, only when it was
     * fetched in the language still in use, so a language switch (which
     * invalidates every query) never leaves a stale translation fresh.
     */
    async seed(queryClient: QueryClient) {
      const schema = await response
      if (
        schema === undefined ||
        languageChanged ||
        resolveRequestLanguage() !== language
      )
        return
      queryClient.setQueryData(
        applicationSchemaQueryOptions(popupId, flowId).queryKey,
        schema,
      )
    },
    release: unsubscribe,
  }
}

/** Resolve an explicit entry separately from the portal's discovery list. */
export function useApplicationEntryFlow(
  popupId: string | undefined,
  identifier: string | null,
) {
  const queryClient = useQueryClient()
  return useQuery({
    queryKey: queryKeys.salesFlows.applicationEntry(popupId ?? "", identifier),
    queryFn: async () => {
      let schema: ReturnType<typeof requestSchemaAlongsideGate> | null = null
      try {
        let entryIdentifier = identifier
        if (!entryIdentifier) {
          const { results } = await SalesFlowsService.listPortalSalesFlows({
            popupId: popupId!,
          })
          if (results.length !== 1) return null
          entryIdentifier = results[0].id
        }
        // Once the flow id is known, ask for its schema in parallel with the
        // gate. A slug is resolved by the gate itself, so it waits.
        if (FLOW_ID.test(entryIdentifier)) {
          schema = requestSchemaAlongsideGate(
            popupId!,
            entryIdentifier.toLowerCase(),
          )
        }
        const flow = await SalesFlowsService.resolvePortalApplicationFlow({
          popupId: popupId!,
          identifier: entryIdentifier,
        })
        // Keep it only for the very flow the gate let in, under the id the
        // page reads it with; the page asks for the schema only after this
        // query resolves.
        if (schema && flow.id === schema.flowId) {
          await schema.seed(queryClient)
        }
        return flow
      } catch (error) {
        if (
          error instanceof ApiError &&
          (error.status === 403 || error.status === 404)
        ) {
          return null
        }
        throw error
      } finally {
        schema?.release()
      }
    },
    enabled: !!popupId,
    // Recheck entry gates when reopening a link, including a recently closed flow.
    staleTime: 0,
  })
}
