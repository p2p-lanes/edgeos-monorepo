import { renderHook, waitFor } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import { SalesFlowsService } from "@/client"
import { TestQueryProvider } from "@/test/query"
import { usePortalDirectSalesFlows } from "./usePortalDirectSalesFlows"

vi.mock("@/client", () => ({
  SalesFlowsService: {
    listPortalDirectSalesFlows: vi.fn().mockResolvedValue({
      results: [
        { id: "flow-1", slug: "weekend", name: "Weekend Pass", order: 0 },
      ],
      paging: { offset: 0, limit: 1, total: 1 },
    }),
  },
}))

describe("usePortalDirectSalesFlows", () => {
  it("fetches portal-listed direct sales options for the popup", async () => {
    const { result } = renderHook(() => usePortalDirectSalesFlows("popup-1"), {
      wrapper: TestQueryProvider,
    })

    await waitFor(() => {
      expect(result.current.data).toHaveLength(1)
    })

    expect(SalesFlowsService.listPortalDirectSalesFlows).toHaveBeenCalledWith({
      popupId: "popup-1",
    })
  })

  it("is disabled when popupId is undefined", () => {
    const { result } = renderHook(() => usePortalDirectSalesFlows(undefined), {
      wrapper: TestQueryProvider,
    })

    expect(result.current.fetchStatus).toBe("idle")
  })
})
