import { renderHook, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { ApplicationsService } from "@/client"
import { TestQueryProvider } from "@/test/query"
import { usePurchasesQuery } from "./useGetPurchases"

vi.mock("@/client", () => ({
  ApplicationsService: {
    getMyPurchases: vi.fn(),
  },
}))

vi.mock("@/hooks/useIsAuthenticated", () => ({
  useIsAuthenticated: () => true,
}))

describe("usePurchasesQuery", () => {
  beforeEach(() => vi.clearAllMocks())

  it("loads active entitlements instead of projecting payment history", async () => {
    const purchases = [
      {
        attendee_id: "attendee-1",
        attendee_name: "Taylor Buyer",
        attendee_category: "main",
        products: [
          {
            id: "product-1",
            tenant_id: "tenant-1",
            popup_id: "popup-1",
            name: "Weekend pass",
            slug: "weekend-pass",
            price: "99.00",
            category: "ticket",
            quantity: 1,
          },
        ],
      },
    ]
    vi.mocked(ApplicationsService.getMyPurchases).mockResolvedValue(purchases)

    const { result } = renderHook(() => usePurchasesQuery("popup-1"), {
      wrapper: TestQueryProvider,
    })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    expect(ApplicationsService.getMyPurchases).toHaveBeenCalledWith({
      popupId: "popup-1",
    })
    expect(result.current.data).toEqual(purchases)
  })

  it("does not query without a popup", () => {
    renderHook(() => usePurchasesQuery(null), { wrapper: TestQueryProvider })

    expect(ApplicationsService.getMyPurchases).not.toHaveBeenCalled()
  })
})
