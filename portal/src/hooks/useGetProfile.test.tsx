import { act, renderHook, waitFor } from "@testing-library/react"
import { beforeEach, expect, it, vi } from "vitest"
import { HumansService } from "@/client"
import { queryKeys } from "@/lib/query-keys"
import { createQueryWrapper, createTestQueryClient } from "@/test/query"
import useGetProfile from "./useGetProfile"

vi.mock("@/client", () => ({
  HumansService: {
    getCurrentHumanInfo: vi.fn(),
    updateCurrentHuman: vi.fn(),
  },
}))

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(HumansService.getCurrentHumanInfo).mockResolvedValue({
    id: "human-1",
    first_name: "Old",
  } as never)
  vi.mocked(HumansService.updateCurrentHuman).mockResolvedValue({
    id: "human-1",
    first_name: "New",
  } as never)
})

it("refreshes applications and checkout lookups that embed the edited person", async () => {
  const client = createTestQueryClient()
  const applications = queryKeys.applications.mine()
  const checkoutLookup = [
    ...queryKeys.applications.mine(),
    "checkout",
    "popup-1",
  ]
  client.setQueryData(applications, [
    { id: "app-1", human: { first_name: "Old" } },
  ])
  client.setQueryData(checkoutLookup, { id: "app-1" })
  const { result } = renderHook(() => useGetProfile(), {
    wrapper: createQueryWrapper(client),
  })
  await waitFor(() => expect(result.current.profile).not.toBeNull())

  await act(async () => {
    await result.current.updateProfile({ first_name: "New" })
  })

  await waitFor(() => expect(result.current.profile?.first_name).toBe("New"))
  expect(client.getQueryState(applications)?.isInvalidated).toBe(true)
  expect(client.getQueryState(checkoutLookup)?.isInvalidated).toBe(true)
})
