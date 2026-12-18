import { queryOptions, useQuery } from "@tanstack/react-query"
import { FormFieldsService } from "@/client"
import { useRequestLanguage } from "@/hooks/useRequestLanguage"
import { queryKeys } from "@/lib/query-keys"
import { staleTimes } from "@/lib/query-stale-times"
import type { ApplicationFormSchema } from "@/types/form-schema"

/**
 * The application form schema for a popup. `salesFlowId` names the target
 * flow (sdd/sales-flows D6 URL scheme, task 9.4); omitted keeps the
 * backend's default-flow resolution.
 *
 * `language` is the language the schema is requested in (see
 * `resolveRequestLanguage`). It is sent explicitly and is part of the key, so
 * a request started in one language can never fill another language's entry.
 */
export const applicationSchemaQueryOptions = (
  popupId: string,
  salesFlowId: string | null | undefined,
  language: string | null,
) =>
  queryOptions({
    queryKey: queryKeys.formSchema.portal(popupId, salesFlowId, language),
    queryFn: async () => {
      const result = await FormFieldsService.getPortalApplicationSchema({
        popupId,
        ...(salesFlowId ? { salesFlowId } : {}),
        ...(language ? { acceptLanguage: language } : {}),
      })
      return result as unknown as ApplicationFormSchema
    },
    staleTime: staleTimes.session,
  })

function schemaTarget(queryKey: readonly unknown[] | undefined) {
  const [, , popupId, filter] = queryKey ?? []
  const flow = (filter as { salesFlowId?: string } | undefined)?.salesFlowId
  return `${String(popupId)}:${flow ?? ""}`
}

export function useApplicationSchema(
  popupId: string | undefined,
  /**
   * Explicit target sales flow chosen from the gathering overview
   * (sdd/sales-flows D6 URL scheme, task 9.4). Omitted keeps the backend's
   * default-flow resolution; null holds the query until route resolution.
   */
  salesFlowId?: string | null,
) {
  const language = useRequestLanguage()
  const options = applicationSchemaQueryOptions(
    popupId ?? "",
    salesFlowId,
    language,
  )
  return useQuery({
    ...options,
    enabled: !!popupId && salesFlowId !== null,
    // Switching language keeps the same form on screen (and what was typed in
    // it) while the translated schema loads. Never across popups or flows.
    placeholderData: (previous, previousQuery) =>
      previousQuery &&
      schemaTarget(previousQuery.queryKey) === schemaTarget(options.queryKey)
        ? previous
        : undefined,
  })
}
