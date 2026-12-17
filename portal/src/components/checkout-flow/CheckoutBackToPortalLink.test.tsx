import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import {
  CheckoutBackToPortalLink,
  resolvePortalBackHref,
} from "./CheckoutBackToPortalLink"

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

const standalone = {
  pathname: "/checkout/festival-2026/general",
  popupSlug: "festival-2026",
  visibleInPortal: true,
  tenant: { landing_mode: "portal" },
}

describe("resolvePortalBackHref", () => {
  it("links a standalone checkout back to its gathering's portal", () => {
    expect(resolvePortalBackHref(standalone)).toBe("/portal/festival-2026")
  })

  it("links back when the tenant has no landing mode set (portal default)", () => {
    expect(resolvePortalBackHref({ ...standalone, tenant: {} })).toBe(
      "/portal/festival-2026",
    )
  })

  it.each([
    ["the gathering is hidden from the portal", { visibleInPortal: false }],
    ["the popup payload does not say", { visibleInPortal: undefined }],
    ["the flag is null", { visibleInPortal: null }],
    ["the tenant is checkout-only", { tenant: { landing_mode: "checkout" } }],
    ["the tenant has not resolved yet", { tenant: null }],
    [
      "the checkout is embedded in the portal shop",
      { pathname: "/portal/festival-2026/shop/general" },
    ],
    [
      "the checkout is the portal's pass purchase",
      { pathname: "/portal/festival-2026/passes/buy" },
    ],
    ["the path is unknown", { pathname: null }],
  ])("renders no link when %s", (_reason, override) => {
    expect(resolvePortalBackHref({ ...standalone, ...override })).toBeNull()
  })
})

describe("CheckoutBackToPortalLink", () => {
  it("is a labelled link to the portal that collapses to its icon on phones", () => {
    render(<CheckoutBackToPortalLink href="/portal/festival-2026" />)

    const link = screen.getByRole("link", { name: "checkout.back_to_portal" })
    expect(link.getAttribute("href")).toBe("/portal/festival-2026")
    expect(link.getAttribute("data-edgeos-part")).toBe("checkout-back")
    // The visible label is hidden below `sm`; the accessible name is not.
    const label = link.querySelector("span")
    expect(label?.textContent).toBe("checkout.back_to_portal")
    expect(label?.classList).toContain("hidden")
    expect(label?.classList).toContain("sm:inline")
  })
})
