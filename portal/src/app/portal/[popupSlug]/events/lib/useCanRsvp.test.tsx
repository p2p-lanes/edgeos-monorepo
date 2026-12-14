import { cleanup, renderHook, waitFor } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { EventParticipantsService } from "@/client"
import { TestQueryProvider } from "@/test/query"
import { useCanRsvp } from "./useCanRsvp"

vi.mock("@/client", () => ({
  EventParticipantsService: { getPortalRsvpEligibility: vi.fn() },
}))
vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({ getCity: () => ({ id: "gathering-1" }) }),
}))
afterEach(cleanup)

it.each([
  "rejected",
  "no_tickets",
  null,
] as const)("reflects the server eligibility decision: %s", async (reason) => {
  vi.mocked(
    EventParticipantsService.getPortalRsvpEligibility,
  ).mockResolvedValue({ allowed: reason === null, reason })
  const { result } = renderHook(() => useCanRsvp(), {
    wrapper: TestQueryProvider,
  })
  await waitFor(() => expect(result.current.isLoading).toBe(false))
  expect(result.current.canRsvp).toBe(reason === null)
  expect(result.current.reason).toBe(reason)
  expect(
    EventParticipantsService.getPortalRsvpEligibility,
  ).toHaveBeenCalledWith({ popupId: "gathering-1" })
})
