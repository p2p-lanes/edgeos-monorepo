import { renderHook } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({
  city: {
    id: "popup-1",
    slug: "summit",
    status: "ended",
    takes_applications: false,
    custom_home_enabled: false,
  } as {
    id: string
    slug: string
    status: string
    effective_status?: string
    takes_applications: boolean
    custom_home_enabled: boolean
  } | null,
  directFlows: [] as Array<{ id: string; slug: string; name: string }>,
}))

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
}))

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

vi.mock("@/hooks/useAuth", () => ({
  default: () => ({ user: { id: "human-1" } }),
}))

vi.mock("@/hooks/useGatheringDoors", () => ({
  useGatheringDoors: () => ({ doors: [] }),
}))

vi.mock("@/hooks/useHumanPopupAccess", () => ({
  useHumanPopupAccess: () => ({ state: "allowed", source: "payment" }),
}))

vi.mock("@/hooks/useCanShareReferrals", () => ({
  useCanShareReferrals: () => false,
}))

vi.mock("@/hooks/usePortalSalesFlows", () => ({
  usePortalSalesFlows: () => ({ data: [] }),
}))

vi.mock("@/hooks/usePortalDirectSalesFlows", () => ({
  usePortalDirectSalesFlows: () => ({ data: mocks.directFlows }),
}))

vi.mock("@/hooks/usePortalUpsaleFlows", () => ({
  usePortalUpsaleFlows: () => ({ data: [] }),
}))

vi.mock("@/hooks/usePortalPrimarySalesFlow", () => ({
  usePortalPrimarySalesFlow: () => ({ data: undefined }),
}))

vi.mock("@/providers/applicationProvider", () => ({
  useApplication: () => ({
    getApplicationsForPopup: () => [],
    getRelevantApplication: () => null,
    participation: null,
  }),
}))

vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({
    getCity: () => mocks.city,
  }),
}))

import useResources from "./useResources"

describe("useResources", () => {
  beforeEach(() => {
    mocks.city = {
      id: "popup-1",
      slug: "summit",
      status: "ended",
      takes_applications: false,
      custom_home_enabled: false,
    }
    mocks.directFlows = []
  })

  it("does not synthesize navigation while no popup is selected", () => {
    mocks.city = null

    const { result } = renderHook(() => useResources())

    expect(result.current.resources).toEqual([])
  })

  it("separates Home from the ended application overview", () => {
    if (mocks.city) mocks.city.custom_home_enabled = true

    const { result } = renderHook(() => useResources())

    expect(result.current.resources.slice(0, 2)).toMatchObject([
      { name: "sidebar.home", path: "/portal/summit" },
      { name: "sidebar.application", path: "/portal/summit/overview" },
    ])
  })

  it("treats an active popup past its last day as ended", () => {
    mocks.city = {
      id: "popup-1",
      slug: "summit",
      status: "active",
      effective_status: "ended",
      takes_applications: false,
      custom_home_enabled: false,
    }
    mocks.directFlows = [
      { id: "direct-1", slug: "merch-store", name: "Merch Store" },
    ]

    const { result } = renderHook(() => useResources())
    const paths = result.current.resources.map((resource) => resource.path)

    expect(paths).not.toContain("/portal/summit/shop/merch-store")
    expect(paths).not.toContain("/portal/summit/shop")
    expect(paths).toContain("/portal/summit/orders")
  })

  it("removes flow links from an ended direct-sale popup while retaining Payments", () => {
    const { result } = renderHook(() => useResources())
    const paths = result.current.resources.map((resource) => resource.path)

    expect(paths).not.toContain("/portal/summit/shop")
    expect(paths).toContain("/portal/summit/orders")
  })

  it("lists an eligible flow directly for an active direct-sale popup", () => {
    if (mocks.city) mocks.city.status = "active"
    mocks.directFlows = [
      { id: "direct-1", slug: "merch-store", name: "Merch Store" },
    ]

    const { result } = renderHook(() => useResources())
    const paths = result.current.resources.map((resource) => resource.path)

    expect(paths).toContain("/portal/summit/shop/merch-store")
    expect(paths).not.toContain("/portal/summit/shop")
  })
})
