import { render, screen, waitFor } from "@testing-library/react"
import type { ReactNode } from "react"
import { beforeEach, describe, expect, it, vi } from "vitest"

const mocks = vi.hoisted(() => ({
  replace: vi.fn(),
  getRelevantApplication: vi.fn(),
  schemaHook: vi.fn(),
  schemaRequest: vi.fn(),
  dynamicForm: vi.fn(),
  applications: [] as Array<Record<string, unknown>>,
  applicationsQueryState: {
    isPending: false,
    isFetching: false,
    isFetchedAfterMount: true,
    isLoadingError: false,
  },
  flowIdentifier: "flow-a" as string | null,
  checkoutSuccess: false,
  portalFlows: undefined as
    | Array<{ id: string; slug: string; name: string }>
    | undefined,
  primaryFlowSlug: null as string | null,
  unlistedFlow: null as { id: string; slug: string; name: string } | null,
  popupAccess: { state: "denied" } as
    | {
        state: "allowed"
        source: "application" | "attendee" | "payment" | "companion"
      }
    | { state: "denied" | "loading" },
  flowState: {
    isPending: false,
    isFetching: false,
    isFetchedAfterMount: true,
    isLoadingError: false,
  } as {
    isPending: boolean
    isFetching: boolean
    isFetchedAfterMount: boolean
    isLoadingError: boolean
    /** A refetch failed while cached data is kept. */
    isRefetchError?: boolean
    /** Waiting for the network. */
    isPaused?: boolean
  },
  refetchFlows: vi.fn(),
  schemaResult: {
    data: {
      base_fields: {},
      custom_fields: {},
      sections: [],
    },
    isPending: false,
    isLoadingError: false,
  },
}))

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mocks.replace }),
  useSearchParams: () => {
    const params = new URLSearchParams()
    if (mocks.flowIdentifier) params.set("flow", mocks.flowIdentifier)
    if (mocks.checkoutSuccess) params.set("checkout", "success")
    return params
  },
}))

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

vi.mock("@edgeos/shared-form-ui", () => ({
  FileUploadProvider: ({ children }: { children: ReactNode }) => children,
}))

vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({
    getCity: () => ({
      id: "popup-1",
      slug: "gathering",
      status: "active",
      takes_applications: true,
      requires_application_fee: true,
      application_fee_amount: "999",
      application_layout: "multi_step",
    }),
    getPopups: () => [],
  }),
}))

vi.mock("@/providers/applicationProvider", () => ({
  useApplication: () => ({
    applications: mocks.applications,
    getRelevantApplication: mocks.getRelevantApplication,
  }),
}))

vi.mock("@/hooks/useGetApplications", () => ({
  useApplicationsQuery: () => mocks.applicationsQueryState,
}))

vi.mock("@/hooks/useApplicationEntryFlow", () => ({
  useApplicationEntryFlow: (_popupId: string, identifier: string | null) => {
    const selected =
      mocks.portalFlows === undefined
        ? undefined
        : identifier
          ? (mocks.unlistedFlow ??
            mocks.portalFlows.find(
              (flow) => flow.id === identifier || flow.slug === identifier,
            ) ??
            null)
          : mocks.portalFlows.length === 1
            ? mocks.portalFlows[0]
            : null
    return {
      data: selected
        ? {
            ...selected,
            requires_application_fee: selected.slug === "attendee",
            application_fee_amount: selected.slug === "attendee" ? "999" : null,
            application_layout: "single_page",
          }
        : selected,
      ...mocks.flowState,
      status:
        mocks.flowState.isLoadingError || mocks.flowState.isRefetchError
          ? "error"
          : mocks.flowState.isPending
            ? "pending"
            : "success",
      fetchStatus: mocks.flowState.isPaused
        ? "paused"
        : mocks.flowState.isFetching
          ? "fetching"
          : "idle",
      refetch: mocks.refetchFlows,
    }
  },
}))

vi.mock("@/hooks/usePortalPrimarySalesFlow", () => ({
  usePortalPrimarySalesFlow: () => ({
    data: mocks.primaryFlowSlug
      ? { flow_slug: mocks.primaryFlowSlug }
      : undefined,
  }),
}))

vi.mock("@/hooks/useHumanPopupAccess", () => ({
  useHumanPopupAccess: () => mocks.popupAccess,
}))

vi.mock("@/hooks/useApplicationSchema", () => ({
  useApplicationSchema: (popupId: string, flowId: string | null) => {
    mocks.schemaHook(popupId, flowId)
    if (flowId) mocks.schemaRequest(flowId)
    return mocks.schemaResult
  },
}))

vi.mock("../events/lib/useFileUpload", () => ({
  useFileUpload: () => ({ uploadFile: vi.fn() }),
}))

vi.mock("@/components/ui/Loader", () => ({
  Loader: () => <div data-testid="loader" />,
}))

vi.mock("./components/dynamic-application-form", () => ({
  DynamicApplicationForm: (props: {
    salesFlowId: string
    existingApplication?: Record<string, unknown> | null
  }) => {
    mocks.dynamicForm(props)
    return <div data-testid="application-form" />
  },
}))

vi.mock("./components/form-header", () => ({
  FormHeader: () => <div data-testid="form-header" />,
}))

vi.mock("./components/section-separator", () => ({
  SectionSeparator: () => null,
}))

import FormPage from "./page"

const MULTI_FLOWS = [
  { id: "flow-a", slug: "attendee", name: "Attendee" },
  { id: "flow-b", slug: "volunteers", name: "Volunteers" },
]

describe("application flow routing", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.flowIdentifier = "flow-a"
    mocks.checkoutSuccess = false
    mocks.portalFlows = MULTI_FLOWS
    mocks.primaryFlowSlug = null
    mocks.unlistedFlow = null
    mocks.popupAccess = { state: "denied" }
    mocks.applicationsQueryState = {
      isPending: false,
      isFetching: false,
      isFetchedAfterMount: true,
      isLoadingError: false,
    }
    mocks.flowState = {
      isPending: false,
      isFetching: false,
      isFetchedAfterMount: true,
      isLoadingError: false,
    }
    const application = {
      id: "application-a",
      popup_id: "popup-1",
      sales_flow_id: "flow-a",
      status: "draft",
    }
    mocks.applications = [application]
    mocks.getRelevantApplication.mockReturnValue(application)
  })

  it("holds the form on the canonical loader while flow discovery is unresolved", () => {
    mocks.portalFlows = undefined
    mocks.flowState = {
      isPending: true,
      isFetching: true,
      isFetchedAfterMount: false,
      isLoadingError: false,
    }

    render(<FormPage />)

    expect(screen.getByTestId("loader")).toBeTruthy()
    expect(screen.queryByTestId("application-form")).toBeNull()
    expect(mocks.replace).not.toHaveBeenCalled()
    expect(mocks.schemaHook).toHaveBeenCalledWith("popup-1", null)
  })

  it("offers a retry, not the form, after the gate check fails", () => {
    mocks.portalFlows = undefined
    mocks.flowState = {
      isPending: false,
      isFetching: false,
      isFetchedAfterMount: true,
      isLoadingError: true,
    }

    render(<FormPage />)

    expect(screen.getByText("application.check_failed")).toBeTruthy()
    screen.getByRole("button", { name: "application.check_retry" }).click()
    expect(mocks.refetchFlows).toHaveBeenCalledOnce()
    expect(screen.queryByTestId("loader")).toBeNull()
    expect(screen.queryByTestId("application-form")).toBeNull()
    expect(mocks.replace).not.toHaveBeenCalled()
  })

  it.each([
    "pending_fee",
    "in review",
    "accepted",
  ])("forwards legacy fee-success links to the overview when the application is %s", (status) => {
    mocks.checkoutSuccess = true
    mocks.getRelevantApplication.mockReturnValue({
      id: "application-a",
      sales_flow_id: "flow-a",
      status,
    })

    render(<FormPage />)

    expect(mocks.replace).toHaveBeenCalledWith(
      "/portal/gathering?flow=flow-a&checkout=success",
    )
    expect(screen.getByTestId("loader")).toBeTruthy()
    expect(screen.queryByTestId("application-form")).toBeNull()
  })

  it("renders the selected-flow form without the redundant chooser panel", () => {
    render(<FormPage />)

    expect(screen.getByTestId("application-form")).toBeTruthy()
    expect(screen.queryByText("Choose how you'd like to apply")).toBeNull()
    expect(
      screen.queryByText(
        "This event has more than one application track. Select one to continue.",
      ),
    ).toBeNull()
    expect(mocks.schemaHook).toHaveBeenCalledWith("popup-1", "flow-a")
    expect(mocks.dynamicForm).toHaveBeenCalledWith(
      expect.objectContaining({ salesFlowId: "flow-a" }),
    )
  })

  it.each([
    "invited",
    "unlisted-id",
  ])("opens an unlisted application selected by %s without adding it to discovery", (identifier) => {
    mocks.flowIdentifier = identifier
    mocks.unlistedFlow = {
      id: "unlisted-id",
      slug: "invited",
      name: "By personal invitation",
    }
    mocks.getRelevantApplication.mockReturnValue(null)

    render(<FormPage />)

    expect(screen.getByTestId("application-form")).toBeTruthy()
    expect(mocks.schemaRequest).toHaveBeenCalledWith("unlisted-id")
    expect(mocks.dynamicForm).toHaveBeenCalledWith(
      expect.objectContaining({
        salesFlowId: "unlisted-id",
        popup: expect.objectContaining({
          requires_application_fee: false,
          application_fee_amount: null,
          application_layout: "single_page",
        }),
      }),
    )
    expect(mocks.replace).not.toHaveBeenCalled()
  })

  it("returns a ticket holder without an application to passes instead of showing a new application form", async () => {
    mocks.applications = []
    mocks.getRelevantApplication.mockReturnValue(null)
    mocks.primaryFlowSlug = "attendee"
    mocks.popupAccess = { state: "allowed", source: "attendee" }

    render(<FormPage />)

    expect(screen.getByTestId("loader")).toBeTruthy()
    expect(screen.queryByTestId("application-form")).toBeNull()
    await waitFor(() =>
      expect(mocks.replace).toHaveBeenCalledWith(
        "/portal/gathering/passes?flow=flow-a",
      ),
    )
  })

  it("preserves the single-flow form route without requiring a flow query", () => {
    mocks.flowIdentifier = null
    mocks.portalFlows = [MULTI_FLOWS[0]]

    render(<FormPage />)

    expect(screen.getByTestId("application-form")).toBeTruthy()
    expect(mocks.schemaHook).toHaveBeenCalledWith("popup-1", "flow-a")
    expect(mocks.replace).not.toHaveBeenCalled()
  })

  it("waits for applications before choosing between a draft and a new form", () => {
    mocks.applications = []
    mocks.applicationsQueryState = {
      isPending: true,
      isFetching: true,
      isFetchedAfterMount: false,
      isLoadingError: false,
    }
    mocks.getRelevantApplication.mockReturnValue(null)

    const { rerender } = render(<FormPage />)

    expect(screen.getByTestId("loader")).toBeTruthy()
    expect(mocks.dynamicForm).not.toHaveBeenCalled()

    const draft = {
      id: "application-a",
      popup_id: "popup-1",
      sales_flow_id: "flow-a",
      status: "draft",
    }
    mocks.applications = [draft]
    mocks.applicationsQueryState = {
      isPending: false,
      isFetching: false,
      isFetchedAfterMount: true,
      isLoadingError: false,
    }
    mocks.getRelevantApplication.mockReturnValue(draft)
    rerender(<FormPage />)

    expect(screen.getByTestId("application-form")).toBeTruthy()
    expect(mocks.dynamicForm).toHaveBeenCalledWith(
      expect.objectContaining({ existingApplication: draft }),
    )
  })

  it("never shows the form from a cached open door when its recheck fails", () => {
    // Cached door, recheck on this opening failed: data stays, but it is not
    // an answer for this visit.
    mocks.flowState = {
      isPending: false,
      isFetching: false,
      isFetchedAfterMount: true,
      isLoadingError: false,
      isRefetchError: true,
    }

    render(<FormPage />)

    expect(screen.getByText("application.check_failed")).toBeTruthy()
    expect(mocks.dynamicForm).not.toHaveBeenCalled()
    expect(mocks.schemaRequest).not.toHaveBeenCalled()
  })

  it("never shows the form from a cached open door while offline", () => {
    mocks.flowState = {
      isPending: false,
      isFetching: false,
      isFetchedAfterMount: false,
      isLoadingError: false,
      isPaused: true,
    }

    render(<FormPage />)

    expect(
      screen.getByText("application.check_offline_description"),
    ).toBeTruthy()
    expect(mocks.dynamicForm).not.toHaveBeenCalled()
  })

  it("keeps the form once this visit's check succeeded, even if a later refetch fails", () => {
    const { rerender } = render(<FormPage />)
    expect(screen.getByTestId("application-form")).toBeTruthy()

    mocks.flowState = { ...mocks.flowState, isRefetchError: true }
    rerender(<FormPage />)

    expect(screen.getByTestId("application-form")).toBeTruthy()
  })

  it("waits for a stale flow refresh on mount without loading on later refetches", () => {
    mocks.flowState = {
      isPending: false,
      isFetching: true,
      isFetchedAfterMount: false,
      isLoadingError: false,
    }

    const { rerender } = render(<FormPage />)
    expect(screen.getByTestId("loader")).toBeTruthy()
    expect(mocks.dynamicForm).not.toHaveBeenCalled()
    expect(mocks.schemaHook).toHaveBeenCalledWith("popup-1", null)
    expect(mocks.schemaRequest).not.toHaveBeenCalled()

    mocks.flowState = {
      ...mocks.flowState,
      isFetching: false,
      isFetchedAfterMount: true,
    }
    rerender(<FormPage />)

    expect(screen.getByTestId("application-form")).toBeTruthy()
    expect(mocks.schemaRequest).toHaveBeenCalledWith("flow-a")

    // A later background refetch keeps the form.
    mocks.flowState = { ...mocks.flowState, isFetching: true }
    rerender(<FormPage />)

    expect(screen.getByTestId("application-form")).toBeTruthy()
  })

  it("does not auto-select a cached single flow before it refreshes to multiple flows", async () => {
    mocks.flowIdentifier = null
    mocks.portalFlows = [MULTI_FLOWS[0]]
    mocks.flowState = {
      isPending: false,
      isFetching: true,
      isFetchedAfterMount: false,
      isLoadingError: false,
    }

    const { rerender } = render(<FormPage />)

    expect(screen.getByTestId("loader")).toBeTruthy()
    expect(mocks.schemaHook).toHaveBeenCalledWith("popup-1", null)
    expect(mocks.schemaRequest).not.toHaveBeenCalled()
    expect(mocks.replace).not.toHaveBeenCalled()

    mocks.portalFlows = MULTI_FLOWS
    mocks.flowState = {
      ...mocks.flowState,
      isFetching: false,
      isFetchedAfterMount: true,
    }
    rerender(<FormPage />)

    expect(mocks.schemaRequest).not.toHaveBeenCalled()
    await waitFor(() =>
      expect(mocks.replace).toHaveBeenCalledWith("/portal/gathering"),
    )
  })

  it("waits for refreshed flows before resolving a newly added selected flow", () => {
    mocks.flowIdentifier = "flow-b"
    mocks.portalFlows = [MULTI_FLOWS[0]]
    mocks.flowState = {
      isPending: false,
      isFetching: true,
      isFetchedAfterMount: false,
      isLoadingError: false,
    }

    const { rerender } = render(<FormPage />)

    expect(screen.getByTestId("loader")).toBeTruthy()
    expect(mocks.schemaHook).toHaveBeenCalledWith("popup-1", null)
    expect(mocks.schemaRequest).not.toHaveBeenCalled()
    expect(mocks.replace).not.toHaveBeenCalled()

    mocks.portalFlows = MULTI_FLOWS
    mocks.flowState = {
      ...mocks.flowState,
      isFetching: false,
      isFetchedAfterMount: true,
    }
    mocks.getRelevantApplication.mockReturnValue(null)
    rerender(<FormPage />)

    expect(mocks.replace).not.toHaveBeenCalled()
    expect(mocks.schemaRequest).toHaveBeenCalledTimes(1)
    expect(mocks.schemaRequest).toHaveBeenCalledWith("flow-b")
    expect(mocks.schemaRequest).not.toHaveBeenCalledWith("flow-a")
    expect(mocks.dynamicForm).toHaveBeenCalledWith(
      expect.objectContaining({ salesFlowId: "flow-b" }),
    )
  })

  it("returns a missing multi-flow selection to the application overview", async () => {
    mocks.flowIdentifier = null

    render(<FormPage />)

    expect(screen.getByTestId("loader")).toBeTruthy()
    expect(screen.queryByTestId("application-form")).toBeNull()
    await waitFor(() =>
      expect(mocks.replace).toHaveBeenCalledWith("/portal/gathering"),
    )
  })

  it("returns an invalid flow selection to the application overview", async () => {
    mocks.flowIdentifier = "unknown-flow"

    render(<FormPage />)

    expect(screen.getByTestId("loader")).toBeTruthy()
    expect(screen.queryByTestId("application-form")).toBeNull()
    await waitFor(() =>
      expect(mocks.replace).toHaveBeenCalledWith("/portal/gathering"),
    )
  })

  it("does not reuse flow A while an in-place flow B request resolves", () => {
    const { rerender } = render(<FormPage />)

    mocks.getRelevantApplication.mockClear()
    mocks.flowIdentifier = "flow-b"
    mocks.portalFlows = undefined
    mocks.flowState = {
      isPending: true,
      isFetching: true,
      isFetchedAfterMount: false,
      isLoadingError: false,
    }
    rerender(<FormPage />)

    expect(screen.getByTestId("loader")).toBeTruthy()
    expect(mocks.getRelevantApplication).not.toHaveBeenCalled()
    expect(mocks.replace).not.toHaveBeenCalled()
  })
})
