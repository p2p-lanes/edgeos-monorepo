import { fireEvent, render, screen } from "@testing-library/react"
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
  default: ({
    nextSectionLabel,
    onContinue,
    onPay,
    isLastSection,
  }: {
    nextSectionLabel?: string
    onContinue?: () => void
    onPay?: () => void
    isLastSection?: boolean
  }) =>
    isLastSection ? (
      <button type="button" onClick={onPay}>
        pay
      </button>
    ) : (
      <button type="button" onClick={onContinue}>
        {nextSectionLabel}
      </button>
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

describe("Review & Confirm as the last section", () => {
  const sections = [
    { id: "intro", label: "Gallery" },
    { id: "passes", label: "The Stays" },
    { id: "buyer", label: "Your details" },
    { id: "confirm", label: "Review & Confirm" },
  ]

  it.each([
    ["intro", "The Stays"],
    ["passes", "Your details"],
    ["buyer", "Review & Confirm"],
  ])("continues forward from %s to %s", (activeSection, nextLabel) => {
    const onGoToNextSection = vi.fn()
    const onGoToConfirm = vi.fn()
    const onPay = vi.fn()
    render(
      <SnapFooter
        footerDesign="pill"
        activeSection={activeSection}
        sections={sections}
        onGoToConfirm={onGoToConfirm}
        onGoToNextSection={onGoToNextSection}
        onPay={onPay}
      />,
    )
    fireEvent.click(screen.getByRole("button", { name: nextLabel }))
    expect(onGoToNextSection).toHaveBeenCalledTimes(1)
    expect(onGoToConfirm).not.toHaveBeenCalled()
    expect(onPay).not.toHaveBeenCalled()
  })

  it("shows the pay action on Review & Confirm", () => {
    const onPay = vi.fn()
    const onGoToNextSection = vi.fn()
    render(
      <SnapFooter
        footerDesign="pill"
        activeSection="confirm"
        sections={sections}
        onGoToNextSection={onGoToNextSection}
        onPay={onPay}
      />,
    )
    fireEvent.click(screen.getByRole("button", { name: "pay" }))
    expect(onPay).toHaveBeenCalledTimes(1)
    expect(onGoToNextSection).not.toHaveBeenCalled()
  })
})
