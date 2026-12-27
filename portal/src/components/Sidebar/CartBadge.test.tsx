import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, within } from "@testing-library/react"
import type { ReactNode } from "react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { type CartLine, EMPTY_CART } from "@/hooks/useCartApi"
import { queryKeys } from "@/lib/query-keys"

const mocks = vi.hoisted(() => ({
  city: null as {
    id: string
    status: string
    effective_status?: string
  } | null,
  resources: [] as Array<Record<string, unknown>>,
  clearCart: vi.fn(),
  useClearCart: vi.fn(),
}))

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, options?: { count?: number }) =>
      options?.count === undefined ? key : `${key}:${options.count}`,
  }),
}))

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    onClick,
  }: {
    href: string
    children: ReactNode
    onClick?: () => void
  }) => (
    <a
      href={href}
      onClick={(event) => {
        event.preventDefault()
        onClick?.()
      }}
    >
      {children}
    </a>
  ),
}))

vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({ getCity: () => mocks.city }),
}))

vi.mock("@/hooks/useResources", () => ({
  default: () => ({ resources: mocks.resources }),
}))

// Signed out, so nothing is fetched: each test seeds the carts it needs.
vi.mock("@/hooks/useIsAuthenticated", () => ({
  useIsAuthenticated: () => false,
}))

vi.mock("@/hooks/useCartApi", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/useCartApi")>()),
  useClearCart: mocks.useClearCart,
}))

import CartBadge from "./CartBadge"

interface Checkout {
  flowId: string
  name: string
  slug: string
  lines: CartLine[]
}

const checkout = (
  flowId: string,
  name: string,
  slug: string,
  lines: CartLine[],
): Checkout => ({ flowId, name, slug, lines })

const renderBadge = (checkouts: Checkout[]) => {
  mocks.resources = checkouts.map(({ flowId, name, slug }) => ({
    name,
    status: "active",
    path: `/portal/summit/shop/${slug}`,
    group: "checkouts",
    salesFlowId: flowId,
  }))
  const queryClient = new QueryClient()
  for (const { flowId, lines } of checkouts) {
    queryClient.setQueryData(queryKeys.cart.byPopup("popup-1", flowId), {
      ...EMPTY_CART,
      lines,
    })
  }
  return render(
    <QueryClientProvider client={queryClient}>
      <CartBadge />
    </QueryClientProvider>,
  )
}

const product = (step_type: string, quantity = 1): CartLine => ({
  kind: "product",
  product_id: `${step_type}-product`,
  quantity,
  price: null,
  step_type,
  assignment: { kind: "unassigned" },
})

const openCart = () =>
  fireEvent.click(screen.getByRole("button", { name: "cartBadge.aria_open" }))

describe("CartBadge", () => {
  beforeEach(() => {
    mocks.city = { id: "popup-1", status: "active" }
    mocks.clearCart.mockReset()
    mocks.useClearCart.mockReset()
    mocks.useClearCart.mockReturnValue({
      mutate: mocks.clearCart,
      isPending: false,
    })
  })

  it("renders nothing while no flow has anything in its cart", () => {
    const { container } = renderBadge([
      checkout("tickets-1", "Event Tickets", "tickets", []),
    ])

    expect(container.firstChild).toBeNull()
  })

  it.each([
    { status: "ended" },
    { status: "active", effective_status: "ended" },
  ])("renders nothing for an ended popup (%o)", (status) => {
    mocks.city = { id: "popup-1", ...status }

    const { container } = renderBadge([
      checkout("tickets-1", "Event Tickets", "tickets", [product("tickets")]),
    ])

    expect(container.firstChild).toBeNull()
  })

  it("links to the checkout of the flow holding the cart, not the home", () => {
    renderBadge([
      checkout("tickets-1", "Event Tickets", "tickets", []),
      checkout("merch-1", "Merch Items", "merch", [product("merch")]),
    ])
    openCart()

    expect(
      screen
        .getByRole("link", { name: "cartBadge.go_to_checkout" })
        .getAttribute("href"),
    ).toBe("/portal/summit/shop/merch")
    // Naming the only flow involved would add nothing.
    expect(screen.queryByText("Merch Items")).toBeNull()
  })

  it("closes once the buyer follows the link, even to the page already open", () => {
    renderBadge([
      checkout("tickets-1", "Event Tickets", "tickets", [product("tickets")]),
    ])
    openCart()
    fireEvent.click(
      screen.getByRole("link", { name: "cartBadge.go_to_checkout" }),
    )

    expect(
      screen.queryByRole("link", { name: "cartBadge.go_to_checkout" }),
    ).toBeNull()
  })

  it("adds up every flow and gives each its own checkout link and clear", () => {
    renderBadge([
      checkout("tickets-1", "Event Tickets", "tickets", [
        product("tickets", 2),
      ]),
      checkout("merch-1", "Merch Items", "merch", [product("merch")]),
    ])

    expect(
      within(
        screen.getByRole("button", { name: "cartBadge.aria_open" }),
      ).getByText("3"),
    ).toBeTruthy()

    openCart()

    const tickets = screen
      .getByRole("heading", { name: "Event Tickets" })
      .closest("section") as HTMLElement
    const merch = screen
      .getByRole("heading", { name: "Merch Items" })
      .closest("section") as HTMLElement
    expect(within(tickets).getByRole("link").getAttribute("href")).toBe(
      "/portal/summit/shop/tickets",
    )
    expect(within(tickets).getByText("cartBadge.passes:2")).toBeTruthy()
    expect(within(merch).getByRole("link").getAttribute("href")).toBe(
      "/portal/summit/shop/merch",
    )
    expect(within(merch).getByText("cartBadge.merch:1")).toBeTruthy()
    expect(mocks.useClearCart).toHaveBeenCalledWith("popup-1", "tickets-1")
    expect(mocks.useClearCart).toHaveBeenCalledWith("popup-1", "merch-1")
  })

  it("asks for confirmation before clearing a cart", () => {
    renderBadge([
      checkout("tickets-1", "Event Tickets", "tickets", [product("tickets")]),
    ])
    openCart()
    fireEvent.click(screen.getByRole("button", { name: "cartBadge.clear" }))
    expect(mocks.clearCart).not.toHaveBeenCalled()

    fireEvent.click(
      screen.getByRole("button", { name: "cartBadge.clear_confirm" }),
    )
    expect(mocks.clearCart).toHaveBeenCalledTimes(1)
  })

  it("describes lines from steps that have no label of their own", () => {
    renderBadge([
      checkout("lunch-1", "Lunch Tickets", "lunch", [product("lunch", 2)]),
    ])
    openCart()

    expect(screen.getByText("cartBadge.items:2")).toBeTruthy()
  })
})
