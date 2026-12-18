import { screen, waitFor } from "@testing-library/react"
import type { ReactElement } from "react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { renderWithQueryClient } from "@/test/query"

const mockReplace = vi.fn()
let mockParams: { popupSlug?: string } = {}
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mockReplace }),
  useParams: () => mockParams,
}))

let authState: { user: { id: string } | null; isUserLoading: boolean }
vi.mock("@/hooks/useAuth", () => ({
  default: () => authState,
}))

let hasToken = false
vi.mock("@/hooks/useIsAuthenticated", () => ({
  useIsAuthenticated: () => hasToken,
}))

const fetches = vi.hoisted(() => ({
  popups: vi.fn(async () => []),
  applications: vi.fn(async () => []),
  groups: vi.fn(async () => []),
  primaryFlow: vi.fn(async (_slug: string) => ({ flow_slug: "main" })),
}))
vi.mock("@/hooks/useGetPopups", () => ({
  portalPopupsQueryOptions: () => ({
    queryKey: ["popups", "portal"],
    queryFn: fetches.popups,
  }),
}))
vi.mock("@/hooks/useGetApplications", () => ({
  myApplicationsQueryOptions: () => ({
    queryKey: ["applications", "mine"],
    queryFn: fetches.applications,
  }),
}))
vi.mock("@/components/Sidebar/hooks/useGetGroups", () => ({
  myGroupsQueryOptions: () => ({
    queryKey: ["groups", "mine"],
    queryFn: fetches.groups,
  }),
}))
vi.mock("@/hooks/usePortalPrimarySalesFlow", () => ({
  portalPrimarySalesFlowQueryOptions: (slug: string) => ({
    queryKey: ["portal-primary-sales-flow", slug],
    queryFn: () => fetches.primaryFlow(slug),
  }),
}))

import Authentication from "./Authentication"

const render = (ui: ReactElement) => renderWithQueryClient(ui)

describe("Authentication", () => {
  beforeEach(() => {
    mockReplace.mockClear()
    window.history.replaceState({}, "", "/")
    mockParams = {}
    hasToken = false
    for (const fetch of Object.values(fetches)) fetch.mockClear()
  })

  it("preserves the requested popup URL when sending a visitor to login", async () => {
    authState = { user: null, isUserLoading: false }
    window.history.replaceState(
      {},
      "",
      "/portal/tech-summit-2025?tab=events#schedule",
    )

    const { container } = render(
      <Authentication>
        <div>Portal content</div>
      </Authentication>,
    )

    await waitFor(() => {
      expect(mockReplace).toHaveBeenCalledWith(
        "/auth?redirect=%2Fportal%2Ftech-summit-2025%3Ftab%3Devents%23schedule",
      )
    })
    expect(
      container.querySelector(".fixed.inset-0.z-50 .animate-spin"),
    ).not.toBeNull()
    expect(screen.queryByText("Portal content")).toBeNull()
  })

  it("renders the requested page for an authenticated visitor", () => {
    authState = { user: { id: "human-1" }, isUserLoading: false }
    hasToken = true

    render(
      <Authentication>
        <div>Portal content</div>
      </Authentication>,
    )

    expect(screen.getByText("Portal content")).toBeTruthy()
    expect(mockReplace).not.toHaveBeenCalled()
  })

  it("retains the full-screen loader while authentication is pending", () => {
    authState = { user: null, isUserLoading: true }
    hasToken = true

    const { container } = render(<Authentication>{null}</Authentication>)

    expect(
      container.querySelector(".fixed.inset-0.z-50 .animate-spin"),
    ).not.toBeNull()
    expect(mockReplace).not.toHaveBeenCalled()
  })

  it("sends a visitor without a token to login even with a cached profile", async () => {
    // Another tab signed out: the profile query is disabled but keeps its data.
    authState = { user: { id: "human-1" }, isUserLoading: false }
    window.history.replaceState({}, "", "/portal/profile")

    render(
      <Authentication>
        <div>Portal content</div>
      </Authentication>,
    )

    await waitFor(() =>
      expect(mockReplace).toHaveBeenCalledWith(
        "/auth?redirect=%2Fportal%2Fprofile",
      ),
    )
    expect(screen.queryByText("Portal content")).toBeNull()
  })

  it("starts the token-only queries while /humans/me is still pending", async () => {
    authState = { user: null, isUserLoading: true }
    hasToken = true
    mockParams = { popupSlug: "festival" }

    render(<Authentication>{null}</Authentication>)

    await waitFor(() => {
      expect(fetches.popups).toHaveBeenCalledTimes(1)
      expect(fetches.applications).toHaveBeenCalledTimes(1)
      expect(fetches.groups).toHaveBeenCalledTimes(1)
      expect(fetches.primaryFlow).toHaveBeenCalledWith("festival")
    })
    // Still gated on the session check.
    expect(mockReplace).not.toHaveBeenCalled()
  })

  it("prefetches nothing for a visitor without a token", async () => {
    authState = { user: null, isUserLoading: false }

    render(<Authentication>{null}</Authentication>)

    await waitFor(() => expect(mockReplace).toHaveBeenCalled())
    for (const fetch of Object.values(fetches)) {
      expect(fetch).not.toHaveBeenCalled()
    }
  })
})
