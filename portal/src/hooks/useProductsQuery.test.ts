import { beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("@/client", () => ({
  ProductsService: { listPortalProducts: vi.fn() },
}))

vi.mock("@/hooks/useIsAuthenticated", () => ({
  useIsAuthenticated: () => true,
}))

vi.mock("@tanstack/react-query", () => ({
  useQuery: vi.fn(),
}))

import { useQuery } from "@tanstack/react-query"
import { useProductsQuery } from "./useProductsQuery"

const mockUseQuery = vi.mocked(useQuery)

describe("useProductsQuery", () => {
  beforeEach(() => {
    mockUseQuery.mockReset()
  })

  it("does not poll outside purchase flows", () => {
    useProductsQuery("popup-1")

    const options = mockUseQuery.mock.calls[0][0]
    expect(options.refetchInterval).toBeUndefined()
    // Falls back to the client's default staleness instead of refetching on
    // every mount.
    expect(options.staleTime).toBeUndefined()
    expect(options.enabled).toBe(true)
  })

  it("keeps stock live while a purchase is under way", () => {
    useProductsQuery("popup-1", "flow-1", true, { live: true })

    expect(mockUseQuery).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: ["products", "popup-1", "flow-1"],
        staleTime: 0,
        refetchInterval: 30_000,
      }),
    )
  })
})
