"use client"

import type { ReactNode } from "react"
import useResolvedAttendees from "@/hooks/useResolvedAttendees"
import PassesProvider from "@/providers/passesProvider"

/**
 * Passes selection state for the portal's Passes page (no sales flow in
 * scope). Bridges `useResolvedAttendees` (which branches on whether anybody
 * applies) into the `PassesProvider` `attendees` prop.
 *
 * Mounted by the Passes page only, not by the portal shell: it loads the
 * person's attendees, categories, purchases and the product catalog, which
 * no other portal page reads. Purchase flows (shop, checkout) mount their own
 * flow-scoped PassesProvider. Must render inside ApplicationProvider and
 * CityProvider so the hook can read both.
 *
 * The door the screen is about (`?flow=`) selects configuration, never
 * people: a person and their party are one set at a popup regardless of how
 * many ways in they hold (sdd/sales-flows-rediseno).
 */
export default function PortalPassesProvider({
  children,
}: {
  children: ReactNode
}) {
  const attendees = useResolvedAttendees()
  return <PassesProvider attendees={attendees}>{children}</PassesProvider>
}
