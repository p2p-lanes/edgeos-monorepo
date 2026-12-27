import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"
import type { ReactNode } from "react"
import ScrollyCheckoutFlow from "./ScrollyCheckoutFlow"

const mockUseSearchParams = vi.fn()
const mockReadAndClearPendingPaymentRedirectState = vi.fn()
const mockRouterReplace = vi.fn()
const retryFlowConfig = vi.fn()
let flowConfigError: string | null = null
let flowConfig: {
  ticket_sales_status?: "open" | "coming_soon"
  coming_soon_title?: string | null
  coming_soon_message?: string | null
} | null = null
let isInitialLoading = false
let availableSteps = ["passes"]
const emptyStepConfigs: never[] = []
const mockMarkStepVisited = vi.fn()

vi.mock("next/navigation", () => ({
  useParams: () => ({ popupSlug: "popup-a" }),
  useSearchParams: () => mockUseSearchParams(),
  useRouter: () => ({ replace: mockRouterReplace }),
}))

vi.mock("@/hooks/usePaymentRedirect", () => ({
  readAndClearPendingPaymentRedirectState: () =>
    mockReadAndClearPendingPaymentRedirectState(),
}))

vi.mock("@/providers/checkoutProvider", () => ({
  useCheckout: () => ({
    availableSteps,
    submitPayment: vi.fn().mockResolvedValue({ success: true }),
    stepConfigs: emptyStepConfigs,
    flowConfig,
    flowConfigError,
    retryFlowConfig,
    isInitialLoading,
    markStepVisited: mockMarkStepVisited,
  }),
}))

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

vi.mock("@/components/ui/Loader", () => ({
  Loader: () => <div>loading</div>,
}))

vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({
    getCity: () => ({ id: "popup_1", slug: "popup-a", name: "Popup A" }),
  }),
}))

vi.mock("./DynamicProductStep", () => ({
  default: () => <div>dynamic-step</div>,
}))

vi.mock("./ScrollySectionNav", () => ({
  default: () => <div>nav</div>,
}))

vi.mock("./SectionHeader", () => ({
  default: () => <div>section-header</div>,
}))

vi.mock("./SnapDotNav", () => ({
  default: () => <div>dot-nav</div>,
}))

vi.mock("./SnapFooter", () => ({
  default: ({ onGoToNextSection }: { onGoToNextSection?: () => void }) => (
    <div>
      footer
      <button type="button" onClick={onGoToNextSection}>
        continue-next
      </button>
    </div>
  ),
}))

vi.mock("./SnapSection", () => ({
  default: ({ children, id }: { children: ReactNode; id: string }) => (
    <section id={id}>{children}</section>
  ),
}))

vi.mock("./steps/PassSelectionSection", () => ({
  default: () => <div>pass-step</div>,
}))

vi.mock("./steps/ConfirmStep", () => ({
  default: () => <div>confirm-step</div>,
}))

vi.mock("./registries/stepRegistry", () => ({
  shouldUseDynamicStep: () => false,
}))

describe("ScrollyCheckoutFlow", () => {
  beforeEach(() => {
    mockReadAndClearPendingPaymentRedirectState.mockReset()
    mockUseSearchParams.mockReset()
    mockRouterReplace.mockReset()
    retryFlowConfig.mockReset()
    flowConfigError = null
    flowConfig = null
    isInitialLoading = false
    availableSteps = ["passes"]
    mockUseSearchParams.mockReturnValue({ get: () => null })
  })

  it("hides the checkout while settings are pending", () => {
    isInitialLoading = true
    render(<ScrollyCheckoutFlow />)
    expect(screen.getByText("loading")).toBeTruthy()
    expect(screen.queryByText("footer")).toBeNull()
  })

  it("shows a retry instead of the payment footer when settings fail", () => {
    flowConfigError = "Checkout fees could not be loaded"
    render(<ScrollyCheckoutFlow />)
    expect(screen.getByRole("alert").textContent).toBe(flowConfigError)
    expect(screen.queryByText("footer")).toBeNull()
    fireEvent.click(
      screen.getByRole("button", { name: "checkout.config_retry" }),
    )
    expect(retryFlowConfig).toHaveBeenCalledOnce()
  })

  it("shows the coming-soon copy instead of the checkout while sales are held", () => {
    flowConfig = {
      ticket_sales_status: "coming_soon",
      coming_soon_title: null,
      coming_soon_message: "Hang tight.",
    }
    render(<ScrollyCheckoutFlow />)
    expect(
      screen.getByRole("heading", { name: "ticketSales.coming_soon_title" }),
    ).toBeTruthy()
    expect(screen.getByText("Hang tight.")).toBeTruthy()
    expect(screen.queryByText("footer")).toBeNull()
  })

  it("redirects to /passes when returning from SimpleFI", async () => {
    mockUseSearchParams.mockReturnValue({
      get: (key: string) => (key === "checkout" ? "success" : null),
    })

    render(<ScrollyCheckoutFlow />)

    await waitFor(() => {
      expect(mockReadAndClearPendingPaymentRedirectState).toHaveBeenCalled()
      expect(mockRouterReplace).toHaveBeenCalledWith("/portal/popup-a/passes")
    })
  })

  it("does not redirect when the return is not checkout-success", async () => {
    mockUseSearchParams.mockReturnValue({
      get: () => null,
    })

    render(<ScrollyCheckoutFlow />)

    await waitFor(() => {
      expect(mockReadAndClearPendingPaymentRedirectState).not.toHaveBeenCalled()
      expect(mockRouterReplace).not.toHaveBeenCalled()
    })
  })

  it("suspends mandatory scroll-snap while gliding to the next section and restores it on finish", () => {
    availableSteps = ["passes", "confirm"]
    const origIO = globalThis.IntersectionObserver
    const origRO = globalThis.ResizeObserver
    const origMatchMedia = window.matchMedia
    class MockObserver {
      observe() {}
      disconnect() {}
      unobserve() {}
    }
    globalThis.IntersectionObserver =
      MockObserver as unknown as typeof IntersectionObserver
    globalThis.ResizeObserver = MockObserver as unknown as typeof ResizeObserver
    window.matchMedia = vi.fn().mockReturnValue({
      matches: false,
    }) as unknown as typeof window.matchMedia

    let now = 1000
    const perfSpy = vi.spyOn(performance, "now").mockImplementation(() => now)
    const rafQueue: FrameRequestCallback[] = []
    const rafSpy = vi
      .spyOn(window, "requestAnimationFrame")
      .mockImplementation((cb) => {
        rafQueue.push(cb)
        return rafQueue.length
      })
    const cancelSpy = vi
      .spyOn(window, "cancelAnimationFrame")
      .mockImplementation(() => {})

    try {
      const { container } = render(
        <div style={{ overflowY: "auto" }} data-testid="scroller">
          <ScrollyCheckoutFlow />
        </div>,
      )
      const scroller = container.querySelector(
        '[data-testid="scroller"]',
      ) as HTMLElement
      Object.defineProperty(scroller, "scrollHeight", {
        value: 2000,
        configurable: true,
      })
      Object.defineProperty(scroller, "clientHeight", {
        value: 800,
        configurable: true,
      })
      scroller.scrollTop = 0

      const confirmEl = document.getElementById("confirm") as HTMLElement
      vi.spyOn(scroller, "getBoundingClientRect").mockReturnValue({
        top: 0,
        bottom: 800,
        left: 0,
        right: 390,
        width: 390,
        height: 800,
        x: 0,
        y: 0,
        toJSON: () => {},
      })
      vi.spyOn(confirmEl, "getBoundingClientRect").mockReturnValue({
        top: 800,
        bottom: 1600,
        left: 0,
        right: 390,
        width: 390,
        height: 800,
        x: 0,
        y: 800,
        toJSON: () => {},
      })

      expect(scroller.style.scrollSnapType).toBe("y mandatory")

      fireEvent.click(screen.getByRole("button", { name: "continue-next" }))

      // During the animation, mandatory snap is suspended so the browser cannot
      // snap intermediate frames back or teleport straight to the destination.
      expect(scroller.style.scrollSnapType).toBe("none")
      expect(rafQueue.length).toBeGreaterThan(0)

      // Mid-animation frame: scrollTop is partway down (neither 0 nor 800).
      now = 1180
      rafQueue.shift()?.(now)
      expect(scroller.scrollTop).toBeGreaterThan(0)
      expect(scroller.scrollTop).toBeLessThan(800)
      expect(scroller.style.scrollSnapType).toBe("none")

      // Final frame: lands at destination and restores mandatory snap.
      now = 2000
      act(() => {
        rafQueue.shift()?.(now)
      })
      expect(scroller.scrollTop).toBe(800)
      expect(scroller.style.scrollSnapType).toBe("y mandatory")
    } finally {
      globalThis.IntersectionObserver = origIO
      globalThis.ResizeObserver = origRO
      window.matchMedia = origMatchMedia
      perfSpy.mockRestore()
      rafSpy.mockRestore()
      cancelSpy.mockRestore()
    }
  })
})
