import { renderHook } from "@testing-library/react"
import { beforeEach, expect, it, vi } from "vitest"
import { TestQueryProvider } from "@/test/query"
import {
  isPrefetchablePortalPath,
  usePortalRoutePrefetch,
} from "./usePortalRoutePrefetch"

const mocks = vi.hoisted(() => ({
  prefetch: vi.fn(),
  prefetchPortalRouteData: vi.fn(),
  city: { id: "popup-1", slug: "summit" } as {
    id: string
    slug: string
  } | null,
}))

vi.mock("next/navigation", () => ({
  useRouter: () => ({ prefetch: mocks.prefetch }),
}))

vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({ getCity: () => mocks.city }),
}))

vi.mock("@/hooks/portalRoutePrefetch", () => ({
  prefetchPortalRouteData: mocks.prefetchPortalRouteData,
}))

beforeEach(() => {
  vi.clearAllMocks()
  mocks.city = { id: "popup-1", slug: "summit" }
  mocks.prefetchPortalRouteData.mockResolvedValue(undefined)
})

it("prefetches each visible route once, however often it is asked", () => {
  const { result, rerender } = renderHook(() => usePortalRoutePrefetch(), {
    wrapper: TestQueryProvider,
  })

  result.current.prefetchRoute("/portal/summit/orders")
  rerender()
  result.current.prefetchRoute("/portal/summit/orders")
  result.current.prefetchRoute("/portal/summit/passes")

  expect(mocks.prefetch.mock.calls).toEqual([
    ["/portal/summit/orders"],
    ["/portal/summit/passes"],
  ])
  expect(mocks.prefetchPortalRouteData).not.toHaveBeenCalled()
})

it("never prefetches links that leave the portal", () => {
  const { result } = renderHook(() => usePortalRoutePrefetch(), {
    wrapper: TestQueryProvider,
  })

  result.current.prefetchRoute("https://example.com/docs")
  result.current.prefetchRoute("//example.com/docs")
  result.current.prefetchIntent("https://example.com/docs")

  expect(mocks.prefetch).not.toHaveBeenCalled()
  expect(mocks.prefetchPortalRouteData).not.toHaveBeenCalled()
})

it("on intent, warms the route and its data for the popup in use", () => {
  const { result } = renderHook(() => usePortalRoutePrefetch(), {
    wrapper: TestQueryProvider,
  })

  result.current.prefetchIntent("/portal/summit/orders")

  expect(mocks.prefetch).toHaveBeenCalledWith("/portal/summit/orders")
  expect(mocks.prefetchPortalRouteData).toHaveBeenCalledWith(
    expect.anything(),
    "/portal/summit/orders",
    { id: "popup-1", slug: "summit" },
  )
})

it("warms no data before a popup is known", () => {
  mocks.city = null
  const { result } = renderHook(() => usePortalRoutePrefetch(), {
    wrapper: TestQueryProvider,
  })

  result.current.prefetchIntent("/portal/profile")

  expect(mocks.prefetch).toHaveBeenCalledWith("/portal/profile")
  expect(mocks.prefetchPortalRouteData).not.toHaveBeenCalled()
})

it.each([
  ["/portal/summit/orders", true],
  ["/portal/summit", true],
  ["/portal/profile", true],
  ["/portal/agentic-access", true],
  ["/portal/other-popup/orders", false],
  ["/portal/summit-2/orders", false],
  ["/checkout/summit", false],
  ["https://example.com/portal/summit", false],
  ["//example.com/portal/summit", false],
])("prefetches %s only for the popup in use: %s", (path, allowed) => {
  expect(isPrefetchablePortalPath(path, "summit")).toBe(allowed)
})

it("never warms another popup's page or data", () => {
  const { result } = renderHook(() => usePortalRoutePrefetch(), {
    wrapper: TestQueryProvider,
  })

  result.current.prefetchRoute("/portal/other-popup/passes")
  result.current.prefetchIntent("/portal/other-popup/orders")

  expect(mocks.prefetch).not.toHaveBeenCalled()
  expect(mocks.prefetchPortalRouteData).not.toHaveBeenCalled()
})
