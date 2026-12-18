import { fireEvent, render, screen } from "@testing-library/react"
import { Home } from "lucide-react"
import { describe, expect, it, vi } from "vitest"
import type { Resource } from "@/types/resources"
import { SidebarProvider } from "../SidebarComponents"
import ResourceMenuItem from "./ResourceMenuItem"

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

vi.mock("next/navigation", () => ({
  usePathname: () => "/portal/summit",
}))

vi.mock("@/hooks/useIsMobile", () => ({ useIsMobile: () => false }))

function renderItem(
  resource: Partial<Resource>,
  onIntent?: (path: string) => void,
) {
  return render(
    <SidebarProvider>
      <ResourceMenuItem
        resource={{ name: "Home", icon: Home, ...resource } as Resource}
        color=""
        onNavigate={vi.fn()}
        onIntent={onIntent}
      />
    </SidebarProvider>,
  )
}

/**
 * On a dark sidebar the body ink is invisible, so every item paints with the
 * sidebar's own foreground instead of inheriting `text-foreground`.
 */
describe("ResourceMenuItem", () => {
  it.each([
    "active",
    "inactive",
  ] as const)("renders a %s item as a sidebar-coloured nav-item hook", (status) => {
    const { container } = renderItem({ status, path: "/portal/summit" })

    const item = container.querySelector('[data-edgeos-part="nav-item"]')
    expect(item?.textContent).toContain("Home")
    expect(item?.classList).toContain("text-sidebar-foreground")
    expect(item?.className).not.toMatch(/\btext-(foreground|black|slate-)/)
  })

  it("keeps the soon badge on the sidebar palette", () => {
    renderItem({ status: "soon", path: "/portal/summit/soon" })

    const badge = screen.getByText("sidebar.soon_badge")
    expect(badge.classList).toContain("text-sidebar-foreground/70")
    expect(badge.className).not.toContain("text-muted-foreground")
  })

  it("reports intent on hover, focus and touch of an openable item", () => {
    const onIntent = vi.fn()
    renderItem({ status: "active", path: "/portal/summit/orders" }, onIntent)

    const item = screen.getByRole("button", { name: "Home" })
    fireEvent.pointerEnter(item)
    fireEvent.focus(item)
    fireEvent.touchStart(item)

    expect(onIntent).toHaveBeenCalledTimes(3)
    expect(onIntent).toHaveBeenCalledWith("/portal/summit/orders")
  })

  it("reports no intent for an item that cannot be opened", () => {
    const onIntent = vi.fn()
    renderItem({ status: "soon", path: "/portal/summit/soon" }, onIntent)

    fireEvent.pointerEnter(screen.getByRole("button", { name: "Home" }))

    expect(onIntent).not.toHaveBeenCalled()
  })
})
