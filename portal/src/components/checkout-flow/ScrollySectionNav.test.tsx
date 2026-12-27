import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import ScrollySectionNav from "./ScrollySectionNav"

vi.mock("@/providers/checkoutProvider", () => ({
  useCheckout: () => ({
    isStepComplete: () => false,
    visitedSteps: new Set<string>(),
    isBuyerInfoComplete: true,
    forcedBuyerFieldsTouched: new Set<string>(),
  }),
}))

const sections = [
  { id: "passes", label: "Passes" },
  { id: "confirm", label: "Confirm" },
]

describe("ScrollySectionNav start content", () => {
  it("leads the row, ahead of the step pills", () => {
    render(
      <ScrollySectionNav
        sections={sections}
        activeSection="passes"
        onSectionClick={() => {}}
        startContent={<a href="/portal/popup-a">back-to-portal</a>}
        extraContent={<span>language</span>}
      />,
    )

    const slot = screen.getByText("back-to-portal").parentElement as HTMLElement
    expect(slot.classList).toContain("shrink-0")
    const row = slot.parentElement as HTMLElement
    expect(row.firstElementChild).toBe(slot)
    // Pills keep their own flexible, centred shell after it.
    const firstPill = screen.getByRole("button", { name: "Passes" })
    expect(
      slot.compareDocumentPosition(firstPill) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    expect(row.lastElementChild?.textContent).toBe("language")
  })

  it("renders nothing extra without it", () => {
    const { container } = render(
      <ScrollySectionNav
        sections={sections}
        activeSection="passes"
        onSectionClick={() => {}}
      />,
    )

    expect(container.querySelector("a")).toBeNull()
  })
})
