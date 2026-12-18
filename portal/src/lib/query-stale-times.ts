/**
 * How long cached server data counts as fresh (React Query `staleTime`).
 *
 * A fresh query is served from the cache when a screen mounts or the window
 * regains focus; a stale one is refetched. Raising a value here is only safe
 * when every mutation of that resource updates or invalidates its query
 * explicitly, so edits show at once regardless of these numbers.
 */
export const staleTimes = {
  /** Client default for anything not listed below. */
  default: 30_000,
  /**
   * Data that rarely changes during a session and that the portal updates
   * itself when it does: the current human, the popups list, the person's
   * groups, sales-flow discovery and form schemas.
   */
  session: 5 * 60_000,
  /**
   * The person's applications. Their own edits invalidate the query; this
   * bounds how long a review decision taken elsewhere takes to show.
   */
  applications: 2 * 60_000,
  /**
   * The person's payments. Checkout and the payment return invalidate them;
   * this bounds a provider confirmation that lands by webhook.
   */
  payments: 60_000,
  /**
   * How long an intent prefetch of the application entry gate (hover, focus,
   * touch of Apply) holds off another intent prefetch. The page itself always
   * rechecks the gate when it opens, unless that prefetch is still in flight.
   */
  entryGatePrefetch: 5_000,
} as const
