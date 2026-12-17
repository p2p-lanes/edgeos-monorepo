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
  }: {
    nextSectionLabel?: string
    onContinue?: () => void
  }) => (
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

describe("review before informational sections", () => {
  const sections = [
    { id: "passes", label: "The Stays" },
    { id: "buyer", label: "Your details" },
    { id: "confirm", label: "Review & Confirm" },
    { id: "gallery", label: "Gallery" },
    { id: "faqs", label: "Frequently Asked Questions" },
    { id: "partners", label: "Partners" },
  ]

  it.each([
    "gallery",
    "faqs",
    "partners",
  ])("returns from %s to Review without submitting payment", (activeSection) => {
    const onGoToConfirm = vi.fn()
    const onGoToNextSection = vi.fn()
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
    fireEvent.click(screen.getByRole("button", { name: "Review & Confirm" }))
    expect(onGoToConfirm).toHaveBeenCalledTimes(1)
    expect(onGoToNextSection).not.toHaveBeenCalled()
    expect(onPay).not.toHaveBeenCalled()
  })

  it("continues forward through purchase options before Review", () => {
    const onGoToNextSection = vi.fn()
    const onGoToConfirm = vi.fn()
    render(
      <SnapFooter
        footerDesign="pill"
        activeSection="passes"
        sections={sections}
        onGoToConfirm={onGoToConfirm}
        onGoToNextSection={onGoToNextSection}
      />,
    )
    fireEvent.click(screen.getByRole("button", { name: "Your details" }))
    expect(onGoToNextSection).toHaveBeenCalledTimes(1)
    expect(onGoToConfirm).not.toHaveBeenCalled()
  })
})
