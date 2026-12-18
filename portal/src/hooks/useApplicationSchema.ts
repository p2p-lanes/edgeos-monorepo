import { queryOptions, useQuery } from "@tanstack/react-query"
import { FormFieldsService } from "@/client"
import { queryKeys } from "@/lib/query-keys"
import type { ApplicationFormSchema } from "@/types/form-schema"

/**
 * The application form schema query, shared by the hook below and by the
 * parallel start in useApplicationEntryFlow, so both use the same cache entry.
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
    staleTime: 5 * 60 * 1000,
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
