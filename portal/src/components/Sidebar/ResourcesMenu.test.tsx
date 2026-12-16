import { act, fireEvent, render, screen, within } from "@testing-library/react"
import { useEffect } from "react"
import { beforeEach, describe, expect, it, vi } from "vitest"

const SidebarComponents = await vi.importActual<
  typeof import("./SidebarComponents")
>("./SidebarComponents")

const resources = [
  {
    name: "Home",
    status: "active" as const,
    path: "/portal/summit",
    group: "commerce" as const,
  },
  {
    name: "Application",
    status: "active" as const,
    path: "/portal/summit/overview",
    group: "commerce" as const,
  },
  {
    name: "Passes",
    status: "active" as const,
    path: "/portal/summit/passes",
    group: "commerce" as const,
  },
  {
    name: "Payments",
    status: "active" as const,
    path: "/portal/summit/orders",
    group: "commerce" as const,
  },
  {
    name: "Attendee",
    status: "active" as const,
    path: "/portal/summit/shop/attendee",
    group: "checkouts" as const,
  },
  {
    name: "Volunteer",
    status: "active" as const,
    path: "/portal/summit/shop/volunteer",
    group: "checkouts" as const,
  },
  {
    name: "Merch Store",
    status: "active" as const,
    path: "/portal/summit/shop/merch-store",
    group: "checkouts" as const,
  },
  {
    name: "Attendee Directory",
    status: "active" as const,
    path: "/portal/summit/attendees",
    group: "community" as const,
  },
  {
    name: "Events",
    status: "active" as const,
    path: "/portal/summit/events",
    group: "community" as const,
    children: [
      {
        name: "Tracks",
        status: "active" as const,
        path: "/portal/summit/events/tracks",
      },
      {
        name: "Venues",
        status: "active" as const,
        path: "/portal/summit/events/venues",
      },
    ],
  },
]

let includeCheckoutResources = true
let configuredSidebar: {
  layout?: (
    | {
        id: string
        type: "section"
        title: string
        items: string[]
        links?: {
          id: string
          label: string
          url: string
          icon?: "house" | "calendar" | "map-pin" | "link" | null
        }[]
      }
    | { id: string; type: "item"; resource: string }
  )[]
  hidden_items?: string[]
} | null = null

const navigation = vi.hoisted(() => ({
  pathname: "/portal/summit/shop/attendee",
  push: vi.fn(),
  setOpenMobile: vi.fn(),
}))

vi.mock("next/navigation", () => ({
  usePathname: () => navigation.pathname,
  useRouter: () => ({ push: navigation.push }),
}))

vi.mock("@/lib/portal-telemetry", () => ({
  trackPortalTelemetry: vi.fn(),
}))

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string) =>
      ({
        "sidebar.navigation": "Portal navigation",
        "sidebar.home": "Home",
        "sidebar.application": "Application",
        "sidebar.overview": "Overview",
        "sidebar.passes": "Passes",
        "sidebar.orders": "Payments",
        "sidebar.events": "Events",
        "sidebar.attendee_directory": "Attendee Directory",
        "sidebar.referrals": "Referrals",
        "sidebar.commerce": "General",
        "sidebar.general": "General",
        "sidebar.checkouts": "Commerce",
        "sidebar.community": "Community",
        "sidebar.mobile_navigation": "Portal navigation menu",
      })[key] ?? key,
  }),
}))

vi.mock("@/hooks/useResources", () => ({
  default: () => ({
    resources: includeCheckoutResources
      ? resources
      : resources.filter((resource) => resource.group !== "checkouts"),
    doorName: null,
  }),
}))

vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({
    getCity: () => ({ sidebar_config: configuredSidebar }),
  }),
}))

let isMobile = true

vi.mock("@/hooks/useIsMobile", () => ({
  useIsMobile: () => isMobile,
}))

vi.mock("./Groups/GroupsResources", () => ({ default: () => null }))

vi.mock("./StatusResource/ResourceMenuItem", () => ({
  default: ({
    resource,
    isActive,
    onNavigate,
  }: {
    resource: { name: string; path: string }
    isActive: boolean
    onNavigate: (path: string) => void
  }) => (
    <a
      aria-current={isActive ? "page" : undefined}
      href={resource.path}
      onClick={(event) => {
        event.preventDefault()
        onNavigate(resource.path)
      }}
    >
      {resource.name}
    </a>
  ),
}))

vi.mock("../ui/separator", () => ({
  Separator: () => <hr data-testid="nav-separator" />,
}))

vi.mock("../ui/tooltip", () => ({
  TooltipProvider: ({ children }: { children: React.ReactNode }) => (
    <>{children}</>
  ),
  Tooltip: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  TooltipContent: ({ children }: { children: React.ReactNode }) => (
    <>{children}</>
  ),
  TooltipTrigger: ({ children }: { children: React.ReactNode }) => (
    <>{children}</>
  ),
}))

vi.mock("./SidebarComponents", () => ({
  SidebarContent: ({ children, ...props }: React.ComponentProps<"div">) => (
    <div {...props}>{children}</div>
  ),
  SidebarGroup: ({ children, ...props }: React.ComponentProps<"section">) => (
    <section {...props}>{children}</section>
  ),
  SidebarGroupContent: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  SidebarGroupLabel: ({ children }: { children: React.ReactNode }) => children,
  SidebarMenu: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  SidebarMenuItem: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  SidebarMenuButton: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  SidebarMenuSub: ({ children }: { children: React.ReactNode }) => (
    <div>{children}</div>
  ),
  useSidebar: () => ({ setOpenMobile: navigation.setOpenMobile }),
}))

import ResourcesMenu from "./ResourcesMenu"

describe("ResourcesMenu", () => {
  beforeEach(() => {
    includeCheckoutResources = true
    configuredSidebar = null
    navigation.pathname = "/portal/summit/shop/attendee"
    navigation.push.mockClear()
    navigation.setOpenMobile.mockClear()
  })

  it("renders General, Commerce, and Community in order", () => {
    render(<ResourcesMenu />)

    expect(
      screen.getByRole("navigation", { name: "Portal navigation" }),
    ).toBeTruthy()
    expect(screen.getByRole("heading", { name: "General" })).toBeTruthy()
    expect(screen.getByRole("heading", { name: "Commerce" })).toBeTruthy()
    expect(screen.getByRole("heading", { name: "Community" })).toBeTruthy()
    expect(
      screen.getAllByRole("heading").map((heading) => heading.textContent),
    ).toEqual(["General", "Commerce", "Community"])
    expect(screen.queryByText("People")).toBeNull()
    expect(screen.queryByText("Shop")).toBeNull()
    expect(screen.queryByText("Orders")).toBeNull()
    expect(screen.getAllByText("Payments")).not.toHaveLength(0)
    expect(screen.getAllByText("Merch Store")).not.toHaveLength(0)
    const commerce = screen.getByRole("region", { name: "General" })
    const checkouts = screen.getByRole("region", { name: "Commerce" })
    expect(
      within(commerce)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Home", "Application", "Passes", "Payments"])
    expect(
      within(checkouts)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Attendee", "Volunteer", "Merch Store"])
    expect(
      screen.getByRole("link", { name: "Home" }).getAttribute("href"),
    ).toBe("/portal/summit")
    expect(
      screen.getByRole("link", { name: "Application" }).getAttribute("href"),
    ).toBe("/portal/summit/overview")
    expect(
      screen.getByRole("link", { name: "Passes" }).getAttribute("href"),
    ).toBe("/portal/summit/passes")
    expect(
      screen
        .getByRole("link", { name: "Attendee" })
        .getAttribute("aria-current"),
    ).toBe("page")
    expect(
      screen.getByRole("link", { name: "Attendee" }).getAttribute("href"),
    ).toBe("/portal/summit/shop/attendee")
    expect(
      screen
        .getByRole("link", { name: "Volunteer" })
        .getAttribute("aria-current"),
    ).toBeNull()
  })

  it("does not render an empty Commerce group", () => {
    includeCheckoutResources = false

    render(<ResourcesMenu />)

    expect(screen.queryByRole("heading", { name: "Commerce" })).toBeNull()
    expect(screen.getByRole("heading", { name: "General" })).toBeTruthy()
    expect(screen.getByRole("heading", { name: "Community" })).toBeTruthy()
  })

  it("reorders existing sections and renders an external-link section", () => {
    configuredSidebar = {
      layout: [
        {
          id: "commerce-options",
          type: "section",
          title: "Commerce options",
          items: ["checkouts"],
          links: [],
        },
        {
          id: "general-details",
          type: "section",
          title: "Gathering details",
          items: ["home", "application", "passes", "orders"],
          links: [],
        },
        {
          id: "external",
          type: "section",
          title: "Venue links",
          items: [],
          links: [
            {
              id: "external",
              label: "Venue website",
              url: "https://example.com",
            },
          ],
        },
        {
          id: "community",
          type: "section",
          title: "Community",
          items: ["directory", "events", "referrals", "groups"],
          links: [],
        },
      ],
    }

    render(<ResourcesMenu />)

    expect(
      screen.getAllByRole("heading").map((heading) => heading.textContent),
    ).toEqual([
      "Commerce options",
      "Gathering details",
      "Venue links",
      "Community",
    ])
    const section = screen.getByRole("region", { name: "Gathering details" })
    expect(
      within(section)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Home", "Application", "Passes", "Payments"])
    expect(
      screen
        .getByRole("link", { name: /^Venue website/ })
        .getAttribute("target"),
    ).toBe("_blank")
    const navigation = screen.getByRole("navigation", {
      name: "Portal navigation",
    })
    expect(navigation.lastElementChild?.getAttribute("data-testid")).toBe(
      "nav-separator",
    )
  })

  it("renders configured links in order with icons, safe target/rel, and drops unsafe ones", () => {
    configuredSidebar = {
      layout: [
        {
          id: "external",
          type: "section",
          title: "Venue links",
          items: [],
          links: [
            {
              id: "a",
              label: "Map",
              url: "https://example.com/map",
              icon: "map-pin",
            },
            { id: "b", label: "Plain", url: "https://example.com/plain" },
            { id: "c", label: "Http", url: "http://example.com" },
            { id: "d", label: "Script", url: "javascript:alert(1)" },
            { id: "e", label: "Creds", url: "https://user:pw@example.com" },
            { id: "f", label: "Space", url: "https://example.com/a b" },
            { id: "g", label: "Backslash", url: "https://example.com\\evil" },
            { id: "h", label: "Relative", url: "/portal/summit" },
            { id: "i", label: "Control", url: "https://example.com/\u0007" },
            {
              id: "j",
              label: "Long",
              url: `https://example.com/${"a".repeat(2048)}`,
            },
            { id: "k", label: "  ", url: "https://example.com/blank" },
            {
              id: "l",
              label: "Cal",
              url: "https://example.com/cal",
              icon: "calendar",
            },
          ],
        },
      ],
    }

    const { container } = render(<ResourcesMenu />)

    const links = screen.getAllByRole("link")
    expect(links.map((link) => link.textContent)).toEqual([
      "Map (opens in a new tab)",
      "Plain (opens in a new tab)",
      "Cal (opens in a new tab)",
    ])
    for (const link of links) {
      expect(link.getAttribute("target")).toBe("_blank")
      expect(link.getAttribute("rel")).toBe("noopener noreferrer")
    }
    expect(links[0].getAttribute("href")).toBe("https://example.com/map")
    expect(links[0].querySelector("svg")?.getAttribute("aria-hidden")).toBe(
      "true",
    )
    // Every link renders a leading icon (default: link) and a trailing indicator.
    for (const link of links) {
      const svgs = link.querySelectorAll("svg")
      expect(svgs).toHaveLength(2)
      for (const svg of svgs) {
        expect(svg.getAttribute("aria-hidden")).toBe("true")
      }
      const indicator = svgs[1]
      expect(indicator.getAttribute("class")).toContain("ml-auto")
      expect(indicator.getAttribute("class")).toContain(
        "group-data-[collapsible=icon]:hidden",
      )
      expect(link.querySelector(".sr-only")?.textContent).toBe(
        " (opens in a new tab)",
      )
    }
    // Links without an icon fall back to the "link" icon; chosen icons win.
    expect(links[1].querySelector("svg")?.getAttribute("class")).toContain(
      "lucide-link",
    )
    expect(links[0].querySelector("svg")?.getAttribute("class")).toContain(
      "lucide-map-pin",
    )
    expect(container.querySelectorAll("svg")).toHaveLength(6)
  })

  it("closes the mobile sheet on external link click without intercepting navigation", () => {
    configuredSidebar = {
      layout: [
        {
          id: "external",
          type: "section",
          title: "Venue links",
          items: [],
          links: [{ id: "a", label: "Venue", url: "https://example.com" }],
        },
      ],
    }

    render(<ResourcesMenu />)

    const notPrevented = fireEvent.click(
      screen.getByRole("link", { name: /^Venue/ }),
    )

    expect(notPrevented).toBe(true)
    expect(navigation.setOpenMobile).toHaveBeenCalledWith(false)
    expect(navigation.push).not.toHaveBeenCalled()
  })

  it("shows links when Home is replaced by a custom page", () => {
    includeCheckoutResources = false
    configuredSidebar = {
      layout: [
        {
          id: "external",
          type: "section",
          title: "Venue links",
          items: [],
          links: [{ id: "a", label: "Venue", url: "https://example.com" }],
        },
      ],
    }

    render(<ResourcesMenu />)

    expect(screen.getByRole("link", { name: /^Venue/ })).toBeTruthy()
    expect(screen.queryByRole("link", { name: "Home" })).toBeNull()
  })

  it("places Home outside sections and hides selected community options", () => {
    configuredSidebar = {
      layout: [
        { id: "standalone-home", type: "item", resource: "home" },
        {
          id: "community",
          type: "section",
          title: "Community",
          items: ["directory", "events", "referrals", "groups"],
          links: [],
        },
        {
          id: "commerce",
          type: "section",
          title: "Commerce",
          items: ["checkouts"],
          links: [],
        },
        {
          id: "general",
          type: "section",
          title: "General",
          items: ["application", "passes", "orders"],
          links: [],
        },
      ],
      hidden_items: ["tracks"],
    }

    render(<ResourcesMenu />)

    const links = screen.getAllByRole("link")
    expect(links[0].textContent).toBe("Home")
    expect(screen.queryByRole("link", { name: "Tracks" })).toBeNull()
    expect(
      screen.getAllByRole("heading").map((heading) => heading.textContent),
    ).toEqual(["Community", "Commerce", "General"])
    expect(
      screen
        .getByRole("link", { name: "Home" })
        .closest("section")
        ?.getAttribute("aria-labelledby"),
    ).toBeNull()
  })

  it("closes the mobile sheet and navigates when an item is clicked", () => {
    render(<ResourcesMenu />)

    fireEvent.click(screen.getByRole("link", { name: "Passes" }))

    expect(navigation.setOpenMobile).toHaveBeenCalledWith(false)
    expect(navigation.push).toHaveBeenCalledWith("/portal/summit/passes")
  })

  it("closes the mobile sheet without navigating when the current page is clicked", () => {
    render(<ResourcesMenu />)

    fireEvent.click(screen.getByRole("link", { name: "Attendee" }))

    expect(navigation.setOpenMobile).toHaveBeenCalledWith(false)
    expect(navigation.push).not.toHaveBeenCalled()
  })

  it("closes the mobile sheet when the route changes from outside the sidebar", () => {
    isMobile = true
    const { Sidebar, SidebarProvider, useSidebar } = SidebarComponents

    const OpenMobileSidebar = () => {
      const { setOpenMobile } = useSidebar()

      useEffect(() => {
        setOpenMobile(true)
      }, [setOpenMobile])

      return (
        <Sidebar>
          <span>Portal content</span>
        </Sidebar>
      )
    }

    const { rerender } = render(
      <SidebarProvider>
        <OpenMobileSidebar />
      </SidebarProvider>,
    )
    expect(screen.getByRole("dialog")).toBeTruthy()

    navigation.pathname = "/portal/summit/passes"
    act(() => {
      rerender(
        <SidebarProvider>
          <OpenMobileSidebar />
        </SidebarProvider>,
      )
    })

    expect(screen.queryByRole("dialog")).toBeNull()
  })

  it("uses the localized name for the mobile navigation sheet", () => {
    isMobile = true
    const { Sidebar, SidebarProvider, useSidebar } = SidebarComponents

    const OpenMobileSidebar = () => {
      const { setOpenMobile } = useSidebar()

      useEffect(() => {
        setOpenMobile(true)
      }, [setOpenMobile])

      return (
        <Sidebar>
          <span>Portal content</span>
        </Sidebar>
      )
    }

    render(
      <SidebarProvider>
        <OpenMobileSidebar />
      </SidebarProvider>,
    )

    expect(screen.getByText("Portal navigation menu")).toBeTruthy()
    expect(screen.getByRole("dialog").className).toContain("portal-chrome")
  })

  it("scopes the desktop wrapper before sidebar foreground is computed", () => {
    isMobile = false
    const { Sidebar, SidebarProvider } = SidebarComponents

    const { container } = render(
      <SidebarProvider>
        <Sidebar>
          <span>Portal content</span>
        </Sidebar>
      </SidebarProvider>,
    )

    expect(container.querySelector("[data-state]")?.className).toContain(
      "portal-chrome text-sidebar-foreground",
    )
  })
})
