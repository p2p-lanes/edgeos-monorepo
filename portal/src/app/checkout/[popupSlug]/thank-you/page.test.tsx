import { render, screen } from "@testing-library/react"
import OpenCheckoutThankYouPage from "./page"

// ---------------------------------------------------------------------------
// Mocks
// ---------------------------------------------------------------------------

const mockPush = vi.fn()
const mockUseTenant = vi.fn()
const mockUseCheckoutRuntime = vi.fn()
let mockSearchParams = new URLSearchParams()

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
  useParams: () => ({ popupSlug: "summer-fest" }),
  useSearchParams: () => mockSearchParams,
}))

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

vi.mock("@/providers/tenantProvider", () => ({
  useTenant: () => mockUseTenant(),
}))

vi.mock("../hooks/useCheckoutRuntime", () => ({
  useCheckoutRuntime: (...args: unknown[]) => mockUseCheckoutRuntime(...args),
}))

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const checkoutModeTenant = {
  tenant: {
    id: "t-1",
    name: "Festival Corp",
    slug: "festival",
    custom_domain_active: true,
    landing_mode: "checkout" as const,
    active_popup_slug: "summer-fest",
    logo_url: null,
    image_url: null,
    icon_url: null,
  },
  isLoading: false,
  error: null,
}

const portalModeTenant = {
  tenant: {
    id: "t-1",
    name: "Festival Corp",
    slug: "festival",
    custom_domain_active: true,
    landing_mode: "portal" as const,
    active_popup_slug: null,
    logo_url: null,
    image_url: null,
    icon_url: null,
  },
  isLoading: false,
  error: null,
}

// ---------------------------------------------------------------------------
// Scenario TY-1: CTA hidden in checkout mode
// ---------------------------------------------------------------------------

describe("OpenCheckoutThankYouPage", () => {
  beforeEach(() => {
    mockPush.mockReset()
    mockSearchParams = new URLSearchParams()
    mockUseCheckoutRuntime.mockReset()
    mockUseCheckoutRuntime.mockReturnValue({ data: undefined })
  })

  it("TY-1: back-to-portal CTA is not rendered in checkout mode", () => {
    mockUseTenant.mockReturnValue(checkoutModeTenant)

    render(<OpenCheckoutThankYouPage />)

    // The CTA button must not be in the DOM
    const cta = screen.queryByText("openCheckout.thank_you_cta")
    expect(cta).toBeNull()
  })

  // Scenario TY-2: CTA visible in portal mode
  it("TY-2: back-to-portal CTA is rendered and functional in portal mode", () => {
    mockUseTenant.mockReturnValue(portalModeTenant)

    render(<OpenCheckoutThankYouPage />)

    const cta = screen.getByText("openCheckout.thank_you_cta")
    expect(cta).toBeTruthy()
  })

  // Scenario TY-3: No broken layout when CTA hidden
  it("TY-3: page renders without broken layout when CTA is hidden", () => {
    mockUseTenant.mockReturnValue(checkoutModeTenant)

    const { container } = render(<OpenCheckoutThankYouPage />)

    // The success icon and thank-you text must still be present
    expect(screen.getByText("openCheckout.thank_you_title")).toBeTruthy()
    expect(screen.getByText("openCheckout.thank_you_description")).toBeTruthy()

    // No empty button placeholder artifact (no buttons at all)
    const buttons = container.querySelectorAll("button")
    expect(buttons.length).toBe(0)
  })

  it("TY-3: page has correct content in portal mode with CTA visible", () => {
    mockUseTenant.mockReturnValue(portalModeTenant)

    render(<OpenCheckoutThankYouPage />)

    expect(screen.getByText("openCheckout.thank_you_title")).toBeTruthy()
    expect(screen.getByText("openCheckout.thank_you_description")).toBeTruthy()
    expect(screen.getByText("openCheckout.thank_you_cta")).toBeTruthy()
  })

  it("loads and renders the flow-owned thank-you config", () => {
    mockUseTenant.mockReturnValue(portalModeTenant)
    mockSearchParams = new URLSearchParams({ flow: "curated-experience" })
    mockUseCheckoutRuntime.mockReturnValue({
      data: {
        popup: {},
        theme_config: {
          thank_you: {
            title: "You're all set, {first_name}",
            description: "Order {order_id} is confirmed.",
          },
        },
      },
    })
    mockSearchParams.set(
      "data",
      btoa(JSON.stringify({ first_name: "Taylor", order_id: "order-7" })),
    )

    render(<OpenCheckoutThankYouPage />)

    expect(mockUseCheckoutRuntime).toHaveBeenCalledWith("summer-fest", {
      flowSlug: "curated-experience",
    })
    expect(screen.getByText("You're all set, Taylor")).toBeTruthy()
    expect(screen.getByText("Order order-7 is confirmed.")).toBeTruthy()
  })

  it("uses the legacy checkout flow when the URL has no flow", () => {
    mockUseTenant.mockReturnValue(portalModeTenant)

    render(<OpenCheckoutThankYouPage />)

    expect(mockUseCheckoutRuntime).toHaveBeenCalledWith("summer-fest", {
      flowSlug: "checkout",
    })
  })

  describe("thank-you config shapes", () => {
    function renderWithTheme(themeConfig: Record<string, unknown>) {
      mockUseTenant.mockReturnValue(portalModeTenant)
      mockUseCheckoutRuntime.mockReturnValue({
        data: { popup: {}, theme_config: themeConfig },
      })
      return render(<OpenCheckoutThankYouPage />)
    }

    function section(container: HTMLElement) {
      return container.querySelector('[data-screen="thank-you"]') as HTMLElement
    }

    it("renders the flat v2 fields the Studio writes", () => {
      mockSearchParams.set(
        "data",
        btoa(
          JSON.stringify({
            first_name: "Taylor",
            items: [{ title: "Full month", qty: 1 }],
          }),
        ),
      )
      const { container } = renderWithTheme({
        thank_you: {
          background_color: "#101820",
          text_color: "#fefefe",
          accent_color: "#f2aa4c",
          cta_label: "Open my passes, {first_name}",
          cta_url: "https://example.com/passes",
          show_order_summary: true,
        },
      })

      expect(section(container).style.backgroundColor).toBe("rgb(16, 24, 32)")
      const cta = screen.getByRole("button", {
        name: "Open my passes, Taylor",
      })
      expect(cta.style.backgroundColor).toBe("rgb(242, 170, 76)")
      expect(
        screen.getByText("openCheckout.thank_you_order_summary"),
      ).toBeTruthy()
    })

    it("still renders the nested shape", () => {
      const { container } = renderWithTheme({
        thank_you: {
          background: { color: "#000000" },
          cta: { label: "Back home" },
          icon: { show: false },
        },
      })

      expect(section(container).style.backgroundColor).toBe("rgb(0, 0, 0)")
      expect(screen.getByRole("button", { name: "Back home" })).toBeTruthy()
      expect(container.querySelector("[data-thank-you-icon]")).toBeNull()
    })

    it("prefers the nested value when both shapes set the same field", () => {
      renderWithTheme({
        thank_you: { cta_label: "Flat label", cta: { label: "Nested label" } },
      })

      expect(screen.getByRole("button", { name: "Nested label" })).toBeTruthy()
      expect(screen.queryByText("Flat label")).toBeNull()
    })

    it("hides the order summary unless the theme turns it on", () => {
      mockSearchParams.set(
        "data",
        btoa(JSON.stringify({ items: [{ title: "Full month", qty: 1 }] })),
      )
      renderWithTheme({ thank_you: { title: "Done" } })

      expect(
        screen.queryByText("openCheckout.thank_you_order_summary"),
      ).toBeNull()
    })

    it("renders a custom icon image from icon_url", () => {
      const { container } = renderWithTheme({
        thank_you: { icon_url: "https://cdn.example.com/icon.svg" },
      })

      const icon = container.querySelector("[data-thank-you-icon] img")
      expect(icon?.getAttribute("src")).toBe("https://cdn.example.com/icon.svg")
    })

    it("ignores an unsafe CTA URL and keeps the default destination", () => {
      renderWithTheme({
        thank_you: { cta_label: "Go", cta_url: "javascript:alert(1)" },
      })

      screen.getByRole("button", { name: "Go" }).click()
      expect(mockPush).toHaveBeenCalledWith("/portal/summer-fest")
    })

    it("paints the theme's thank-you background and marks the title", () => {
      const { container } = renderWithTheme({
        backgrounds: { thank_you: { type: "solid", color: "#336699" } },
        thank_you: { title: "Done" },
      })

      const layer = section(container).querySelector(
        '[data-edgeos-part="background-layer"]',
      ) as HTMLElement
      expect(layer.parentElement).toBe(section(container))
      expect(layer.style.backgroundColor).toBe("rgb(51, 102, 153)")
      expect(
        container.querySelector('[data-edgeos-part="page-title"]')?.textContent,
      ).toBe("Done")
    })
  })
})
