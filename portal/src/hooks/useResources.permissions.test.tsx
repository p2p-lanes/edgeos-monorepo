import { cleanup, renderHook } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const state = vi.hoisted(() => ({
  city: {
    id: "popup-1",
    slug: "india",
    status: "active",
    takes_applications: true,
    show_attendee_directory: true,
  } as null | {
    id: string
    slug: string
    status: string
    takes_applications: boolean
    show_attendee_directory: boolean
    events_enabled?: boolean
    calendar_access?: string
  },
  popupsLoaded: true,
  applicationsLoading: false,
  participationLoading: false,
  applications: [] as { status: string }[],
  participation: null as null | { type: string; application_status: string },
  access: "loading",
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
vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({
    getCity: () => state.city,
    popupsLoaded: state.popupsLoaded,
  }),
}))
vi.mock("@/providers/applicationProvider", () => ({
  useApplication: () => ({
    getApplicationsForPopup: () => state.applications,
    participation: state.participation,
    applicationsLoading: state.applicationsLoading,
    participationLoading: state.participationLoading,
  }),
}))
vi.mock("@/hooks/useHumanPopupAccess", () => ({
  useHumanPopupAccess: () => ({ state: state.access }),
}))
vi.mock("@/hooks/useGatheringDoors", () => ({
  useGatheringDoors: () => ({ doors: [], isLoading: true }),
}))
vi.mock("@/hooks/usePortalSalesFlows", () => ({
  usePortalSalesFlows: () => ({ data: undefined, isPending: true }),
}))
vi.mock("@/hooks/usePortalDirectSalesFlows", () => ({
  usePortalDirectSalesFlows: () => ({ data: undefined, isPending: true }),
}))
vi.mock("@/hooks/usePortalUpsaleFlows", () => ({
  usePortalUpsaleFlows: () => ({ data: undefined, isPending: true }),
}))

vi.mock("@/hooks/usePortalPrimarySalesFlow", () => ({
  usePortalPrimarySalesFlow: () => ({ data: undefined, isPending: true }),
}))
vi.mock("@/hooks/useCanShareReferrals", () => ({
  useCanShareReferrals: () => false,
}))

import useResources from "./useResources"

afterEach(cleanup)
beforeEach(() => {
  state.city = {
    id: "popup-1",
    slug: "india",
    status: "active",
    takes_applications: true,
    show_attendee_directory: true,
  }
  state.popupsLoaded = true
  state.applicationsLoading = false
  state.participationLoading = false
  state.applications = []
  state.participation = null
  state.access = "denied"
})

const directoryStatus = (
  resources: ReturnType<typeof useResources>["resources"],
) =>
  resources.find((resource) => resource.path === "/portal/india/attendees")
    ?.status

const agenticAccess = (
  resources: ReturnType<typeof useResources>["resources"],
) => resources.find((resource) => resource.path === "/portal/agentic-access")

describe("useResources permission readiness", () => {
  it("waits for popup configuration before making an access decision", () => {
    state.city = null
    state.popupsLoaded = false
    // A query disabled because there is no popup is also pending in React Query.
    state.participationLoading = true
    const { result, rerender } = renderHook(() => useResources())
    expect(result.current.permissionsLoading).toBe(true)
    expect(result.current.resources).toEqual([])
    state.popupsLoaded = true
    rerender()
    expect(result.current.permissionsLoading).toBe(false)
  })

  it("waits independently for applications and participation without granting access", () => {
    state.applicationsLoading = true
    state.participationLoading = true
    const { result, rerender } = renderHook(() => useResources())
    expect(result.current.permissionsLoading).toBe(true)
    expect(directoryStatus(result.current.resources)).toBe("hidden")
    state.applicationsLoading = false
    rerender()
    expect(result.current.permissionsLoading).toBe(true)
    state.participationLoading = false
    rerender()
    expect(result.current.permissionsLoading).toBe(false)
    expect(directoryStatus(result.current.resources)).toBe("hidden")
  })

  it("keeps the existing accepted-application rule and ignores unrelated pending queries", () => {
    state.applications = [{ status: "accepted" }]
    const { result } = renderHook(() => useResources())
    expect(result.current.permissionsLoading).toBe(false)
    expect(directoryStatus(result.current.resources)).toBe("active")
  })

  it("shows events and directory to an attendee with ticket-based popup access", () => {
    state.access = "allowed"
    const { result } = renderHook(() => useResources())
    expect(result.current.permissionsLoading).toBe(false)
    expect(directoryStatus(result.current.resources)).toBe("active")
    expect(
      result.current.resources.find(
        (resource) => resource.path === "/portal/india/events",
      )?.status,
    ).toBe("active")
  })

  it("allows an accepted companion after their participation resolves", () => {
    state.participationLoading = true
    const { result, rerender } = renderHook(() => useResources())
    expect(result.current.permissionsLoading).toBe(true)
    state.participationLoading = false
    state.participation = { type: "companion", application_status: "accepted" }
    rerender()
    expect(result.current.permissionsLoading).toBe(false)
    expect(directoryStatus(result.current.resources)).toBe("active")
  })

  it("keeps a pending participant or disabled directory denied once queries settle", () => {
    state.applications = [{ status: "in review" }]
    const { result, rerender } = renderHook(() => useResources())
    expect(result.current.permissionsLoading).toBe(false)
    expect(directoryStatus(result.current.resources)).toBe("hidden")
    state.applications = [{ status: "accepted" }]
    state.city!.show_attendee_directory = false
    rerender()
    expect(directoryStatus(result.current.resources)).toBe("hidden")
  })

  it("does not wait for participation when nobody applies, or expose a directory", () => {
    state.city!.takes_applications = false
    state.applicationsLoading = true
    state.participationLoading = true
    const { result } = renderHook(() => useResources())
    expect(result.current.permissionsLoading).toBe(false)
    expect(directoryStatus(result.current.resources)).toBeUndefined()
  })

  it("shows Agentic access to a ticket holder when nobody applies", () => {
    state.city!.takes_applications = false
    state.access = "allowed"

    const { result } = renderHook(() => useResources())

    expect(agenticAccess(result.current.resources)?.status).toBe("active")
  })

  it("lists Venues under Events and Agentic access as its own item", () => {
    state.access = "allowed"
    const sidebar = () => {
      const { result } = renderHook(() => useResources())
      return {
        eventChildren: result.current.resources
          .find((resource) => resource.name === "sidebar.events")
          ?.children?.map((resource) => resource.name),
        agentic: agenticAccess(result.current.resources),
      }
    }

    // Default (applications) branch.
    expect(sidebar().eventChildren).toEqual(["sidebar.venues"])
    expect(sidebar().agentic?.group).toBe("community")

    // Companion branch.
    state.participation = { type: "companion", application_status: "accepted" }
    expect(sidebar().eventChildren).toEqual(["sidebar.venues"])
    expect(sidebar().agentic?.status).toBe("active")

    // Nobody-applies branch.
    state.participation = null
    state.city!.takes_applications = false
    expect(sidebar().eventChildren).toEqual(["sidebar.venues"])
    expect(sidebar().agentic?.status).toBe("active")
  })

  it("shows Agentic access with only the attendee directory enabled", () => {
    state.access = "allowed"
    state.city!.events_enabled = false
    state.city!.show_attendee_directory = true

    const { result } = renderHook(() => useResources())

    expect(agenticAccess(result.current.resources)?.status).toBe("active")
  })

  it("hides Agentic access when neither events nor the directory is enabled", () => {
    state.access = "allowed"
    state.city!.events_enabled = false
    state.city!.show_attendee_directory = false

    const { result } = renderHook(() => useResources())

    expect(agenticAccess(result.current.resources)?.status).toBe("hidden")
  })

  it("offers a restricted calendar the backend grants without participation", () => {
    state.access = "denied"
    const eventsStatus = () => {
      const { result } = renderHook(() => useResources())
      return result.current.resources.find((r) => r.name === "sidebar.events")
        ?.status
    }

    state.city!.calendar_access = "public"
    expect(eventsStatus()).toBe("hidden")
    for (const level of ["signed_in", "accepted", "ticket", "closed"]) {
      state.city!.calendar_access = level
      state.city!.events_enabled = true
      expect(eventsStatus()).toBe("active")
      state.city!.events_enabled = false
      expect(eventsStatus()).toBe("hidden")
    }
  })

  it("waits for the existing access query when the popup has ended", () => {
    state.city!.status = "ended"
    state.access = "loading"
    const { result, rerender } = renderHook(() => useResources())
    expect(result.current.permissionsLoading).toBe(true)
    state.access = "allowed"
    rerender()
    expect(result.current.permissionsLoading).toBe(false)
    expect(directoryStatus(result.current.resources)).toBe("active")
  })
})
