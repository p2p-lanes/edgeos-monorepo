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
 * All payments owned by the current Human for a given popup.
 *
 * Calls `GET /payments/my/popup/{popup_id}` which combines both
 * application-linked and direct-sale payments via the dual-path predicate.
 */
export const humanPaymentsQueryOptions = (
  popupId: string,
  options?: HumanPaymentsQueryOptions,
) => {
  const { offset = 0, limit = 50 } = options ?? {}
  return queryOptions({
    queryKey: queryKeys.payments.byPopup(popupId),
    queryFn: async (): Promise<PaymentPortalPublic[]> => {
      const result = await PaymentsService.listMyPaymentsByPopup({
        popupId,
        skip: offset,
        limit,
      })
      return result.results
    },
    // Checkout and the payment return invalidate `payments.all`.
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
