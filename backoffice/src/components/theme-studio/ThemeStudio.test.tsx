import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import type { ReactNode } from "react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import type { ThemeStateResponse } from "@/client"

const mockShowSuccessToast = vi.fn()
const mockShowErrorToast = vi.fn()

vi.mock("@tanstack/react-router", () => ({
  useBlocker: () => ({
    status: "idle",
    reset: vi.fn(),
    proceed: vi.fn(),
  }),
}))

vi.mock("@/client", () => ({
  TenantsService: {
    getTenant: vi.fn(),
    getTenantTheme: vi.fn(),
    saveTenantThemeDraft: vi.fn(),
    discardTenantThemeDraft: vi.fn(),
    publishTenantTheme: vi.fn(),
  },
  PopupsService: {
    getPopup: vi.fn(),
    getPopupTheme: vi.fn(),
    savePopupThemeDraft: vi.fn(),
    discardPopupThemeDraft: vi.fn(),
    publishPopupTheme: vi.fn(),
  },
  SalesFlowsService: {
    listSalesFlows: vi.fn(),
    getSalesFlowTheme: vi.fn(),
    saveSalesFlowThemeDraft: vi.fn(),
    discardSalesFlowThemeDraft: vi.fn(),
    publishSalesFlowTheme: vi.fn(),
  },
}))

vi.mock("@/hooks/useCustomToast", () => ({
  default: () => ({
    showSuccessToast: mockShowSuccessToast,
    showErrorToast: mockShowErrorToast,
  }),
}))

import { PopupsService, SalesFlowsService, TenantsService } from "@/client"
import { ThemeStudio } from "./ThemeStudio"

function makeWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
}

const BASE_THEME_STATE: ThemeStateResponse = {
  published: null,
  draft: null,
  inherited: {
    schema_version: 2,
    preset: "clean_studio",
  },
  effective_published: {
    schema_version: 2,
    preset: "clean_studio",
  },
  effective_draft: {
    schema_version: 2,
    preset: "clean_studio",
  },
  has_unpublished_changes: false,
}

describe("ThemeStudio", () => {
  beforeEach(() => {
    vi.clearAllMocks()

    vi.mocked(TenantsService.getTenant).mockResolvedValue({
      id: "tenant-1",
      name: "Edge Org",
      slug: "demo",
      custom_domain: null,
      custom_domain_active: false,
    } as Awaited<ReturnType<typeof TenantsService.getTenant>>)

    vi.mocked(PopupsService.getPopup).mockResolvedValue({
      id: "popup-1",
      name: "Edge Esmeralda",
      slug: "esmeralda",
      tagline: "A popup village in California",
      location: "Healdsburg, CA",
    } as Awaited<ReturnType<typeof PopupsService.getPopup>>)

    vi.mocked(SalesFlowsService.listSalesFlows).mockResolvedValue({
      results: [
        {
          id: "flow-1",
          name: "General Passes",
          slug: "general",
        },
      ],
      paging: { limit: 100, offset: 0, total: 1 },
    } as Awaited<ReturnType<typeof SalesFlowsService.listSalesFlows>>)

    vi.mocked(PopupsService.getPopupTheme).mockResolvedValue(BASE_THEME_STATE)
  })

  it("applies a preset, updates Instant Stage live, saves draft, and publishes live", async () => {
    const draftState: ThemeStateResponse = {
      ...BASE_THEME_STATE,
      draft: { schema_version: 2, preset: "midnight_neon" },
      effective_draft: { schema_version: 2, preset: "midnight_neon" },
      has_unpublished_changes: true,
    }
    const publishedState: ThemeStateResponse = {
      ...BASE_THEME_STATE,
      published: { schema_version: 2, preset: "midnight_neon" },
      draft: null,
      effective_published: { schema_version: 2, preset: "midnight_neon" },
      effective_draft: { schema_version: 2, preset: "midnight_neon" },
      has_unpublished_changes: false,
    }

    vi.mocked(PopupsService.savePopupThemeDraft).mockResolvedValue(draftState)
    vi.mocked(PopupsService.publishPopupTheme).mockResolvedValue(publishedState)

    render(<ThemeStudio tenantId="tenant-1" popupId="popup-1" />, {
      wrapper: makeWrapper(),
    })

    // Wait for theme state to hydrate
    await waitFor(() => {
      expect(screen.getByTestId("instant-preview-canvas")).toBeInTheDocument()
    })

    expect(screen.getByTestId("theme-status-pill")).toHaveTextContent(
      "Published",
    )
    expect(screen.getByTestId("instant-preview-canvas")).toHaveAttribute(
      "data-theme-mode",
      "light",
    )

    // Apply Midnight Neon preset
    fireEvent.click(screen.getByRole("button", { name: /midnight neon/i }))

    expect(screen.getByTestId("instant-preview-canvas")).toHaveAttribute(
      "data-theme-mode",
      "dark",
    )
    expect(screen.getByTestId("theme-status-pill")).toHaveTextContent(
      "Unsaved edits",
    )

    // Save Draft
    fireEvent.click(screen.getByRole("button", { name: /save draft/i }))

    await waitFor(() => {
      expect(PopupsService.savePopupThemeDraft).toHaveBeenCalledWith({
        popupId: "popup-1",
        requestBody: {
          theme_config: {
            schema_version: 2,
            preset: "midnight_neon",
          },
        },
      })
    })

    await waitFor(() => {
      expect(screen.getByTestId("theme-status-pill")).toHaveTextContent(
        "Unpublished draft",
      )
    })

    // Publish Live
    fireEvent.click(screen.getByRole("button", { name: /publish live/i }))

    await waitFor(() => {
      expect(PopupsService.publishPopupTheme).toHaveBeenCalledWith({
        popupId: "popup-1",
      })
    })

    await waitFor(() => {
      expect(screen.getByTestId("theme-status-pill")).toHaveTextContent(
        "Published",
      )
    })
    expect(mockShowSuccessToast).toHaveBeenCalledWith("Theme published live")
  })

  it("discards an existing server draft after confirmation", async () => {
    vi.mocked(PopupsService.getPopupTheme).mockResolvedValue({
      ...BASE_THEME_STATE,
      draft: { schema_version: 2, preset: "warm_organic" },
      effective_draft: { schema_version: 2, preset: "warm_organic" },
      has_unpublished_changes: true,
    })
    vi.mocked(PopupsService.discardPopupThemeDraft).mockResolvedValue(
      BASE_THEME_STATE,
    )

    render(<ThemeStudio tenantId="tenant-1" popupId="popup-1" />, {
      wrapper: makeWrapper(),
    })

    await waitFor(() => {
      expect(screen.getByTestId("theme-status-pill")).toHaveTextContent(
        "Unpublished draft",
      )
    })

    // First click opens confirmation AlertDialog without discarding yet
    fireEvent.click(screen.getByRole("button", { name: /discard draft/i }))
    expect(PopupsService.discardPopupThemeDraft).not.toHaveBeenCalled()
    expect(
      await screen.findByText(/discard unpublished draft\?/i),
    ).toBeInTheDocument()

    // Confirming inside the AlertDialog executes the discard
    const confirmButtons = screen.getAllByRole("button", {
      name: /^discard draft$/i,
    })
    fireEvent.click(confirmButtons[confirmButtons.length - 1])

    await waitFor(() => {
      expect(PopupsService.discardPopupThemeDraft).toHaveBeenCalledWith({
        popupId: "popup-1",
      })
    })

    await waitFor(() => {
      expect(screen.getByTestId("theme-status-pill")).toHaveTextContent(
        "Published",
      )
    })
  })

  it("sends empty {} (not null) when resetting a published scope and saving/publishing", async () => {
    vi.mocked(PopupsService.getPopupTheme).mockResolvedValue({
      ...BASE_THEME_STATE,
      published: { schema_version: 2, preset: "midnight_neon" },
      effective_published: { schema_version: 2, preset: "midnight_neon" },
      effective_draft: { schema_version: 2, preset: "midnight_neon" },
    })
    vi.mocked(PopupsService.savePopupThemeDraft).mockResolvedValue({
      ...BASE_THEME_STATE,
      published: { schema_version: 2, preset: "midnight_neon" },
      draft: {},
      has_unpublished_changes: true,
    })
    vi.mocked(PopupsService.publishPopupTheme).mockResolvedValue(
      BASE_THEME_STATE,
    )

    render(<ThemeStudio tenantId="tenant-1" popupId="popup-1" />, {
      wrapper: makeWrapper(),
    })

    await waitFor(() => {
      expect(
        screen.getByRole("button", { name: /reset scope overrides/i }),
      ).toBeInTheDocument()
    })

    fireEvent.click(
      screen.getByRole("button", { name: /reset scope overrides/i }),
    )
    expect(screen.getByTestId("theme-status-pill")).toHaveTextContent(
      "Unsaved edits",
    )

    fireEvent.click(screen.getByRole("button", { name: /publish live/i }))

    await waitFor(() => {
      expect(PopupsService.savePopupThemeDraft).toHaveBeenCalledWith({
        popupId: "popup-1",
        requestBody: { theme_config: {} },
      })
    })
    await waitFor(() => {
      expect(PopupsService.publishPopupTheme).toHaveBeenCalledWith({
        popupId: "popup-1",
      })
    })
  })

  it("shows an explicit error state with Retry when loading a scope fails", async () => {
    vi.mocked(PopupsService.getPopupTheme)
      .mockRejectedValueOnce(new Error("Network error"))
      .mockResolvedValueOnce(BASE_THEME_STATE)

    render(<ThemeStudio tenantId="tenant-1" popupId="popup-1" />, {
      wrapper: makeWrapper(),
    })

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /could not load theme/i,
    )

    fireEvent.click(screen.getByRole("button", { name: /retry/i }))

    await waitFor(() => {
      expect(screen.getByTestId("instant-preview-canvas")).toBeInTheDocument()
    })
  })

  it("guards workspace popupId changes with the unsaved-edits dialog when dirty", async () => {
    vi.mocked(PopupsService.getPopup).mockImplementation(
      ({ popupId }) =>
        Promise.resolve(
          popupId === "popup-2"
            ? {
                id: "popup-2",
                name: "Edge Patagonia",
                slug: "patagonia",
              }
            : {
                id: "popup-1",
                name: "Edge Esmeralda",
                slug: "esmeralda",
              },
        ) as ReturnType<typeof PopupsService.getPopup>,
    )

    const wrapper = makeWrapper()
    const { rerender } = render(
      <ThemeStudio tenantId="tenant-1" popupId="popup-1" />,
      { wrapper },
    )

    await waitFor(() => {
      expect(screen.getByTestId("instant-preview-canvas")).toBeInTheDocument()
    })

    // Make a local edit so the scope is dirty
    fireEvent.click(screen.getByRole("button", { name: /midnight neon/i }))
    expect(screen.getByTestId("theme-status-pill")).toHaveTextContent(
      "Unsaved edits",
    )

    // Change workspace popupId -> should open confirmation dialog instead of dropping edits
    rerender(<ThemeStudio tenantId="tenant-1" popupId="popup-2" />)

    expect(await screen.findByText("Unsaved theme edits")).toBeInTheDocument()
    expect(PopupsService.getPopupTheme).not.toHaveBeenCalledWith({
      popupId: "popup-2",
    })

    // Confirming "Discard & switch" switches to popup-2
    fireEvent.click(screen.getByRole("button", { name: /discard & switch/i }))

    await waitFor(() => {
      expect(PopupsService.getPopupTheme).toHaveBeenCalledWith({
        popupId: "popup-2",
      })
    })
  })
})
