"use client"

import { queryOptions, useQuery } from "@tanstack/react-query"
import { CheckoutService } from "@/client"

/** The popup's primary sales flow. Public: needs only the popup slug. */
export const portalPrimarySalesFlowQueryOptions = (
  popupSlug: string | undefined,
) =>
  queryOptions({
    queryKey: ["portal-primary-sales-flow", popupSlug],
    queryFn: () => CheckoutService.getPrimaryCheckoutFlow({ slug: popupSlug! }),
    staleTime: 5 * 60 * 1000,
  })

export function usePortalPrimarySalesFlow(popupSlug: string | undefined) {
  return useQuery({
    ...portalPrimarySalesFlowQueryOptions(popupSlug),
    enabled: !!popupSlug,
  })
}
