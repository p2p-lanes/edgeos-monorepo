import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import SnapFooter from "./SnapFooter"

vi.mock("@/providers/checkoutProvider", () => ({
  useCheckout: () => ({ cart: { passes: [], merch: [] } }),
}))
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string) => (key === "checkout.step_short.passes" ? "Passes" : key),
  }),
}))
vi.mock("./CartFooter", () => ({
  default: ({ nextSectionLabel }: { nextSectionLabel?: string }) => (
    <button type="button">{nextSectionLabel}</button>
  ),
}))
vi.mock("./CartItemList", () => ({ default: () => null }))

describe("configured checkout labels", () => {
  it("keeps the configured Stay name instead of the generic Passes label", () => {
    render(
      <SnapFooter
        footerDesign="pill"
        activeSection="intro"
        sections={[
          { id: "intro", label: "Welcome" },
          { id: "passes", label: "The Stays" },
        ]}
      />,
    )
    expect(screen.getByRole("button", { name: "The Stays" })).toBeTruthy()
    expect(screen.queryByText("Passes")).toBeNull()
  })
})
