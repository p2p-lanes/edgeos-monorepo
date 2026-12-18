import { queryOptions, useQuery } from "@tanstack/react-query"
import { FormFieldsService } from "@/client"
import { queryKeys } from "@/lib/query-keys"
import { staleTimes } from "@/lib/query-stale-times"
import type { ApplicationFormSchema } from "@/types/form-schema"

/**
 * The application form schema for a popup. `salesFlowId` names the target
 * flow (sdd/sales-flows D6 URL scheme, task 9.4); omitted keeps the
 * backend's default-flow resolution.
 */
export const applicationSchemaQueryOptions = (
  popupId: string,
  salesFlowId?: string | null,
) =>
  queryOptions({
    queryKey: queryKeys.formSchema.portal(popupId, salesFlowId),
    queryFn: async () => {
      const result = await FormFieldsService.getPortalApplicationSchema(
        salesFlowId ? { popupId, salesFlowId } : { popupId },
      )
      return result as unknown as ApplicationFormSchema
    },
    staleTime: staleTimes.session,
  })

export function useApplicationSchema(
  popupId: string | undefined,
  /**
   * Explicit target sales flow chosen from the gathering overview
   * (sdd/sales-flows D6 URL scheme, task 9.4). Omitted keeps the backend's
   * default-flow resolution; null holds the query until route resolution.
   */
  salesFlowId?: string | null,
) {
  return useQuery({
    ...applicationSchemaQueryOptions(popupId ?? "", salesFlowId),
    enabled: !!popupId && salesFlowId !== null,
  })
}
