import { queryOptions, useQuery } from "@tanstack/react-query"
import { FormFieldsService } from "@/client"
import { queryKeys } from "@/lib/query-keys"
import type { ApplicationFormSchema } from "@/types/form-schema"

/** The schema request itself, as the query below makes it. */
export async function requestApplicationSchema(
  popupId: string,
  salesFlowId?: string | null,
): Promise<ApplicationFormSchema> {
  const result = await FormFieldsService.getPortalApplicationSchema(
    salesFlowId ? { popupId, salesFlowId } : { popupId },
  )
  return result as unknown as ApplicationFormSchema
}

/**
 * The application form schema query. Shared with useApplicationEntryFlow,
 * which seeds this exact entry when it already holds the response.
 */
export const applicationSchemaQueryOptions = (
  popupId: string,
  salesFlowId?: string | null,
) =>
  queryOptions({
    queryKey: queryKeys.formSchema.portal(popupId, salesFlowId),
    queryFn: () => requestApplicationSchema(popupId, salesFlowId),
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
