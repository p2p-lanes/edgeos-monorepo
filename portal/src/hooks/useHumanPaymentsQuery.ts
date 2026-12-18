import { queryOptions, useQuery } from "@tanstack/react-query"
import type { PaymentPortalPublic } from "@/client"
import { PaymentsService } from "@/client"
import { queryKeys } from "@/lib/query-keys"
import { staleTimes } from "@/lib/query-stale-times"

export interface HumanPaymentsQueryOptions {
  offset?: number
  limit?: number
}

/**
 * Page size shared by every screen that lists a popup's payments (Payments,
 * Passes, invoices), so they read one cache entry instead of each keeping a
 * differently truncated copy.
 */
export const HUMAN_PAYMENTS_PAGE_SIZE = 100

/**
 * All payments owned by the current Human for a given popup.
 *
 * Calls `GET /payments/my/popup/{popup_id}` which combines both
 * application-linked and direct-sale payments via the dual-path predicate.
 * The page requested is part of the key.
 */
export const humanPaymentsQueryOptions = (
  popupId: string,
  options?: HumanPaymentsQueryOptions,
) => {
  const page = {
    skip: options?.offset ?? 0,
    limit: options?.limit ?? HUMAN_PAYMENTS_PAGE_SIZE,
  }
  return queryOptions({
    queryKey: queryKeys.payments.byPopup(popupId, page),
    queryFn: async (): Promise<PaymentPortalPublic[]> => {
      const result = await PaymentsService.listMyPaymentsByPopup({
        popupId,
        skip: page.skip,
        limit: page.limit,
      })
      return result.results
    },
    // Payment changes invalidate `payments.all` (see invalidatePaymentData).
    staleTime: staleTimes.payments,
  })
}

/** The query is disabled when `popupId` is null/undefined. */
export function useHumanPaymentsQuery(
  popupId: string | null | undefined,
  options?: HumanPaymentsQueryOptions,
) {
  return useQuery({
    ...humanPaymentsQueryOptions(popupId ?? "", options),
    enabled: popupId != null && popupId !== "",
  })
}

export default useHumanPaymentsQuery
