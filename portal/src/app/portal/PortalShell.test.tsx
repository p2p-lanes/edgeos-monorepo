import { render } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

let pathname = "/portal/summit/orders"
let sidebarState: "expanded" | "collapsed" = "expanded"

vi.mock("next/navigation", () => ({
  usePathname: () => pathname,
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock("@/components/Authentication", () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

vi.mock("@/components/profile/ProfileCompletionReminder", () => ({
  default: () => <div data-testid="profile-completion-reminder" />,
}))

vi.mock("@/components/Providers", () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

vi.mock("@/components/Sidebar/SidebarComponents", () => ({
  Sidebar: ({ children, className }: React.ComponentProps<"aside">) => (
    <aside data-testid="portal-sidebar" className={className}>
      {children}
    </aside>
  ),
  SidebarInset: ({
    children,
    className,
  }: {
    children: React.ReactNode
    className?: string
  }) => (
    <section data-testid="portal-inset" className={className}>
      {children}
    </section>
  ),
  SidebarTrigger: () => <button type="button">Toggle sidebar</button>,
  useSidebar: () => ({ state: sidebarState }),
}))

vi.mock("@/components/common/LanguageSwitcher", () => ({
  LanguageSwitcher: () => <div>Language</div>,
}))

vi.mock("@/components/MobilePopupSwitcher", () => ({
  MobilePopupSwitcher: () => <div>Popup switcher</div>,
}))

vi.mock("@/components/Sidebar/CartBadge", () => ({
  default: () => <div>Cart</div>,
}))

vi.mock("@/components/Sidebar/PopupsMenu", () => ({ default: () => null }))
vi.mock("@/components/Sidebar/ResourcesMenu", () => ({ default: () => null }))
vi.mock("@/components/Sidebar/FooterMenu", () => ({ default: () => null }))

vi.mock("@/components/Sidebar/hooks/useBreadcrumbNameMapping", () => ({
  default: () => ({ nameMapping: {}, isLoading: false }),
}))

vi.mock("@/components/Sidebar/BreadcrumbSegment", () => ({
  default: () => <span>Payments</span>,
}))

vi.mock("@/hooks/useIsMobile", () => ({ useIsMobile: () => false }))

vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({
    getCity: () => ({ name: "Summit", slug: "summit" }),
  }),
}))

let resolvedTheme: Record<string, unknown> = {}

vi.mock("@/providers/themeProvider", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/providers/themeProvider")>()),
  useResolvedTheme: () => resolvedTheme,
}))

import PortalShell from "./PortalShell"

function expectPortalBoundary(getByTestId: (id: string) => HTMLElement) {
  expect(getByTestId("portal-sidebar").classList).toContain("portal-chrome")
  expect(getByTestId("portal-inset").classList).toContain("portal-chrome")
  expect(getByTestId("portal-inset").classList).toContain("text-foreground")
  const portalScroll = document.querySelector("#portal-scroll")
  expect(portalScroll?.classList).toContain("portal-chrome")
  expect(portalScroll?.classList).toContain("bg-background")
}

describe("PortalShell", () => {
  beforeEach(() => {
    pathname = "/portal/summit/orders"
    sidebarState = "expanded"
    resolvedTheme = {}
    document.documentElement.style.setProperty("--background", "#111111")
    document.documentElement.style.setProperty("--foreground", "#f5f5f5")
  })

  it("keeps Portal chrome and canvas inside the fixed token boundary", () => {
    const { getByTestId } = render(
      <PortalShell>
        <div>Payments content</div>
      </PortalShell>,
    )

    expect(document.querySelector("header")?.classList).toContain(
      "portal-chrome",
    )
    expectPortalBoundary(getByTestId)
  })

  it("establishes a foreground after overriding dark gathering tokens", () => {
    const { getByTestId } = render(
      <PortalShell>
        <p data-testid="ordinary-content">Ordinary content</p>
      </PortalShell>,
    )

    const inset = getByTestId("portal-inset")
    expect(inset.classList).toContain("portal-chrome")
    expect(inset.classList).toContain("text-foreground")
    expect(inset.contains(getByTestId("ordinary-content"))).toBe(true)
  })

  it("keeps the profile canvas scoped when the Portal header is absent", () => {
    pathname = "/portal/profile"

    const { getByTestId } = render(
      <PortalShell>
        <div>Profile content</div>
      </PortalShell>,
    )

    expect(document.querySelector("header")).toBeNull()
    expect(
      document.querySelector("[data-testid='profile-completion-reminder']"),
    ).toBeNull()
    expectPortalBoundary(getByTestId)
  })

  it.each([
    "/portal/summit/shop/volunteers",
    "/portal/summit/passes/buy",
  ])("hides the Portal header on checkout route %s", (checkoutPath) => {
    pathname = checkoutPath

    const { getByTestId } = render(
      <PortalShell>
        <div>Checkout content</div>
      </PortalShell>,
    )

    expect(document.querySelector("header")).toBeNull()
    expectPortalBoundary(getByTestId)
  })

  it("keeps a mobile sidebar trigger on checkout and makes room for it", () => {
    pathname = "/portal/summit/shop/volunteers"

    const { getByRole } = render(
      <PortalShell>
        <div>Checkout content</div>
      </PortalShell>,
    )

    const bar = getByRole("button", { name: "Toggle sidebar" }).parentElement
    expect(bar?.classList).toContain("lg:hidden")
    expect(document.querySelector("#portal-scroll")?.classList).toContain(
      "max-lg:[--checkout-chrome-top:3rem]",
    )
  })

  describe("checkout sidebar bar on desktop", () => {
    function renderCheckout() {
      pathname = "/portal/summit/passes/buy"
      return render(
        <PortalShell>
          <div>Checkout content</div>
        </PortalShell>,
      )
    }

    function checkoutBar() {
      return document.querySelector<HTMLElement>(
        '[data-edgeos-part="checkout-sidebar-bar"]',
      )
    }

    it("stays mobile-only while the desktop sidebar is expanded", () => {
      sidebarState = "expanded"
      renderCheckout()

      // Rendered (so phones keep their trigger) but hidden from lg up, where
      // the open sidebar already is the way around the portal.
      expect(checkoutBar()?.classList).toContain("lg:hidden")
      expect(document.querySelector("#portal-scroll")?.classList).toContain(
        "max-lg:[--checkout-chrome-top:3rem]",
      )
    })

    it("shows on desktop too once the sidebar is collapsed", () => {
      sidebarState = "collapsed"
      const { getByRole } = renderCheckout()

      const bar = checkoutBar()
      expect(bar).not.toBeNull()
      expect(bar?.classList).not.toContain("lg:hidden")
      expect(
        bar?.contains(getByRole("button", { name: "Toggle sidebar" })),
      ).toBe(true)
      // The offset follows the bar to every width so fixed checkout chrome
      // still clears it on desktop.
      const scroll = document.querySelector("#portal-scroll")
      expect(scroll?.classList).toContain("[--checkout-chrome-top:3rem]")
      expect(scroll?.classList).not.toContain(
        "max-lg:[--checkout-chrome-top:3rem]",
      )
    })

    it.each([
      "icon_rail",
      "top_nav",
    ])("stays mobile-only on the %s shell, whose desktop sidebar is pinned closed", (shell) => {
      sidebarState = "collapsed"
      resolvedTheme = { layout: { portal_shell: shell } }
      renderCheckout()

      expect(checkoutBar()?.classList).toContain("lg:hidden")
    })

    it("never renders outside checkout", () => {
      sidebarState = "collapsed"
      render(
        <PortalShell>
          <div>Payments content</div>
        </PortalShell>,
      )

      expect(checkoutBar()).toBeNull()
    })
  })

  it("leaves the chrome offset unset outside checkout", () => {
    render(
      <PortalShell>
        <div>Payments content</div>
      </PortalShell>,
    )

    expect(document.querySelector("#portal-scroll")?.className).not.toContain(
      "--checkout-chrome-top",
    )
  })

  describe("branding footer", () => {
    it("closes portal pages with the theme's footer text", () => {
      resolvedTheme = { branding: { footer_text: "  Edge City India 2026  " } }

      render(
        <PortalShell>
          <div>Payments content</div>
        </PortalShell>,
      )

      const footer = document.querySelector('[data-edgeos-part="footer"]')
      expect(footer?.tagName).toBe("FOOTER")
      expect(footer?.textContent).toBe("Edge City India 2026")
      // Inside the scroller, right after the page column: the column grows
      // to push the footer to the bottom of short pages and never shrinks
      // below its content, so long pages can't paint past the footer.
      expect(footer?.parentElement?.id).toBe("portal-scroll")
      const page = footer?.previousElementSibling
      expect(page?.hasAttribute("data-portal-page")).toBe(true)
      expect(page?.textContent).toBe("Payments content")
      expect(page?.classList).toContain("grow")
      expect(page?.classList).toContain("shrink-0")
      expect(page?.classList).not.toContain("h-full")
    })

    it("centers the page column only when the theme sets a content width", () => {
      resolvedTheme = { layout: { content_width: "standard" } }

      render(
        <PortalShell>
          <div>Payments content</div>
        </PortalShell>,
      )

      const page = document.querySelector("[data-portal-page]")
      expect(page?.className).toContain("max-w-[var(--portal-content-max-width")
      expect(page?.classList).not.toContain("h-full")
    })

    it("lets a full-bleed page opt out of the content column", () => {
      resolvedTheme = { layout: { content_width: "standard" } }

      render(
        <PortalShell>
          <div data-portal-full-bleed="">Custom home</div>
        </PortalShell>,
      )

      expect(document.querySelector("[data-portal-page]")?.classList).toContain(
        "has-[[data-portal-full-bleed]]:max-w-none",
      )
    })

    it("keeps the footer text clear of the floating help button", () => {
      resolvedTheme = { branding: { footer_text: "Edge City India 2026" } }

      render(
        <PortalShell>
          <div>Payments content</div>
        </PortalShell>,
      )

      expect(
        document.querySelector('[data-edgeos-part="footer"]')?.className,
      ).toContain("[body:has([data-portal-help-button])_&]:px-20")
    })

    it("reserves room for a page's fixed mobile bottom bar after the footer", () => {
      resolvedTheme = { branding: { footer_text: "Edge City India 2026" } }

      render(
        <PortalShell>
          <div data-portal-bottom-bar="">Buy bar</div>
        </PortalShell>,
      )

      expect(document.querySelector("#portal-scroll")?.className).toContain(
        "max-lg:has-[[data-portal-bottom-bar]]:pb-16",
      )
    })

    it("renders no footer when the text is empty or blank", () => {
      resolvedTheme = { branding: { footer_text: "   " } }

      render(
        <PortalShell>
          <div>Payments content</div>
        </PortalShell>,
      )

      expect(document.querySelector('[data-edgeos-part="footer"]')).toBeNull()
      expect(
        document.querySelector("[data-portal-page]")?.className,
      ).not.toContain("max-w-")
    })

    it("keeps checkout immersive without the footer", () => {
      pathname = "/portal/summit/passes/buy"
      resolvedTheme = { branding: { footer_text: "Edge City India 2026" } }

      render(
        <PortalShell>
          <div>Checkout content</div>
        </PortalShell>,
      )

      expect(document.querySelector('[data-edgeos-part="footer"]')).toBeNull()
    })
  })
})
