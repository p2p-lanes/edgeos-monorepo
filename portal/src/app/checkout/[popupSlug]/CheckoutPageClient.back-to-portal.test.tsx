/**
 * A standalone checkout (`/checkout/{popup}/{flow}`) offers a way back to the
 * portal only when that portal really lists the gathering. A dead link on a
 * checkout-only tenant, or on a gathering kept out of the portal, would be
 * worse than none, and inside the portal the sidebar is already the way back.
 */
import { render } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import CheckoutPageClient from "./CheckoutPageClient"

const mockNavigation = vi.hoisted(() => ({
  pathname: "/checkout/festival-2026/general",
}))
const mockTenant = vi.hoisted(() => ({
  value: { landing_mode: "portal" } as { landing_mode?: string } | null,
}))
let popupOverride: Record<string, unknown> = {}

vi.mock("next/navigation", () => ({
  usePathname: () => mockNavigation.pathname,
  useRouter: () => ({ replace: vi.fn() }),
}))

vi.mock("@/providers/tenantProvider", () => ({
  useOptionalTenant: () =>
    mockTenant.value ? { tenant: mockTenant.value } : null,
}))

vi.mock("./hooks/useCheckoutRuntime", () => ({
  useCheckoutRuntime: () => ({
    data: {
      popup: {
        id: "popup-1",
        slug: "festival-2026",
        name: "Festival 2026",
        ...popupOverride,
      },
      selected_flow: { id: "flow-1", slug: "general" },
      flow_type: "direct_sale",
      products: [],
      ticketing_steps: [],
    },
    isLoading: false,
    isError: false,
  }),
}))

// The runtime is stubbed down to the one prop this seam hands it, rendered
// through the real link so the assertion is on what a buyer would see.
vi.mock("@/components/checkout-flow/OpenCheckoutRuntime", async () => {
  const { CheckoutBackToPortalLink } = await import(
    "@/components/checkout-flow/CheckoutBackToPortalLink"
  )
  return {
    OpenCheckoutRuntime: ({
      portalBackHref,
    }: {
      portalBackHref?: string | null
    }) => (
      <div data-testid="runtime">
        {portalBackHref ? (
          <CheckoutBackToPortalLink href={portalBackHref} />
        ) : null}
      </div>
    ),
  }
})

vi.mock("@/hooks/useAuth", () => ({ default: () => ({ user: null }) }))

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

function backLink() {
  return document.querySelector<HTMLAnchorElement>(
    '[data-edgeos-part="checkout-back"]',
  )
}

describe("CheckoutPageClient back to portal", () => {
  beforeEach(() => {
    mockNavigation.pathname = "/checkout/festival-2026/general"
    mockTenant.value = { landing_mode: "portal" }
    popupOverride = { visible_in_portal: true }
  })

  it("links a standalone checkout of a portal-listed gathering back to it", () => {
    render(<CheckoutPageClient popupSlug="festival-2026" flowSlug="general" />)

    expect(backLink()?.getAttribute("href")).toBe("/portal/festival-2026")
  })

  it("omits the link when the gathering is not visible in the portal", () => {
    popupOverride = { visible_in_portal: false }
    render(<CheckoutPageClient popupSlug="festival-2026" flowSlug="general" />)

    expect(document.querySelector('[data-testid="runtime"]')).not.toBeNull()
    expect(backLink()).toBeNull()
  })

  it("omits the link when the popup payload does not carry the flag", () => {
    popupOverride = {}
    render(<CheckoutPageClient popupSlug="festival-2026" flowSlug="general" />)

    expect(backLink()).toBeNull()
  })

  it("omits the link on a checkout-only tenant", () => {
    mockTenant.value = { landing_mode: "checkout" }
    render(<CheckoutPageClient popupSlug="festival-2026" flowSlug="general" />)

    expect(backLink()).toBeNull()
  })

  it("omits the link inside the portal, where the sidebar is the way back", () => {
    mockNavigation.pathname = "/portal/festival-2026/shop/general"
    render(
      <CheckoutPageClient
        popupSlug="festival-2026"
        flowSlug="general"
        returnContext="portal"
      />,
    )

    expect(document.querySelector('[data-testid="runtime"]')).not.toBeNull()
    expect(backLink()).toBeNull()
  })

  it("waits for the tenant before offering the link", () => {
    mockTenant.value = null
    render(<CheckoutPageClient popupSlug="festival-2026" flowSlug="general" />)

    expect(backLink()).toBeNull()
  })
})
