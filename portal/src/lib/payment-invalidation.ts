import type { QueryClient } from "@tanstack/react-query"
import { queryKeys } from "@/lib/query-keys"

/**
 * Refresh everything a payment changes: the person's payments (every popup,
 * page and screen-specific list under `payments.all`), their applications
 * (balance, status, credit) and, for the popup paid in, what they hold
 * there. Shared by every place a payment is created, completed, released or
 * confirmed, so none of them forgets a list.
 */
export function invalidatePaymentData(
  client: QueryClient,
  popupId?: string | null,
): Promise<void> {
  return Promise.all([
    client.invalidateQueries({ queryKey: queryKeys.applications.mine() }),
    client.invalidateQueries({ queryKey: queryKeys.payments.all }),
    ...(popupId
      ? [
          client.invalidateQueries({
            queryKey: queryKeys.purchases.byPopup(popupId),
          }),
          // The /passes view also reads the human-attendees query (via
          // passesProvider), which embeds products per attendee.
          client.invalidateQueries({
            queryKey: queryKeys.attendees.byHumanPopup(popupId),
          }),
          client.invalidateQueries({
            queryKey: queryKeys.salesFlows.portalUpsale(popupId),
          }),
        ]
      : []),
  ]).then(() => undefined)
}
