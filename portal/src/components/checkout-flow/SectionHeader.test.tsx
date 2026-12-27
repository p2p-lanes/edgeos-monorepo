import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"
import SectionHeader from "./SectionHeader"

describe("SectionHeader", () => {
  it("prevents configured titles from forming icon-font ligatures", () => {
    render(<SectionHeader title="Meals Plan" variant="snap" />)

    const title = screen.getByRole("heading", { name: "Meals Plan" })

    expect(title.querySelectorAll("[data-title-char]")).toHaveLength(
      "MealsPlan".length,
    )
    expect(title.textContent).toBe("Meals Plan")
  })

  it("keeps each word of the title on one line", () => {
    render(<SectionHeader title="Select your Passes" variant="snap" />)

    const title = screen.getByRole("heading", { name: "Select your Passes" })
    const words = title.querySelectorAll(":scope > span.whitespace-nowrap")
    expect(Array.from(words, (word) => word.textContent)).toEqual([
      "Select",
      "your",
      "Passes",
    ])
  })

  it("renders the configured title and watermark exactly once each", () => {
    const { container } = render(
      <SectionHeader title="Meals Plan" watermark="Tickets" variant="snap" />,
    )

    expect(screen.getAllByRole("heading", { name: "Meals Plan" })).toHaveLength(
      1,
    )
    const watermarks = container.querySelectorAll('p[aria-hidden="true"]')
    expect(watermarks).toHaveLength(1)
    expect(watermarks[0].textContent).toBe("Tickets")
  })

  it.each([
    undefined,
    "snap",
  ])("marks the %s step header as a checkout-step hook", (variant) => {
    const { container } = render(
      <SectionHeader title="Tickets" subtitle="Pick yours" variant={variant} />,
    )

    const step = container.querySelector('[data-edgeos-part="checkout-step"]')
    expect(step?.textContent).toContain("Tickets")
    const header = container.querySelector(
      '[data-edgeos-part="checkout-step-header"]',
    )
    expect(header?.textContent).toContain("Tickets")
  })

  it("marks the snap watermark as a checkout-watermark hook", () => {
    const { container } = render(
      <SectionHeader title="Meals Plan" watermark="Tickets" variant="snap" />,
    )

    const watermark = container.querySelector(
      '[data-edgeos-part="checkout-watermark"]',
    )
    expect(watermark?.textContent).toBe("Tickets")
  })

  it.each([
    undefined,
    "",
    "  ",
  ])("repeats the title when the watermark is %j", (watermark) => {
    const { container } = render(
      <SectionHeader title="Tickets" watermark={watermark} variant="snap" />,
    )

    const mark = container.querySelector(
      '[data-edgeos-part="checkout-watermark"]',
    )
    expect(mark?.textContent).toBe("Tickets")
  })

  it("gives the watermark the same casing as the title", () => {
    const style = document.createElement("style")
    style.textContent = "[data-section-title] { text-transform: uppercase; }"
    document.head.appendChild(style)
    try {
      const { container } = render(
        <SectionHeader title="Tickets" variant="snap" />,
      )

      const mark = container.querySelector<HTMLElement>(
        '[data-edgeos-part="checkout-watermark"]',
      )
      expect(mark?.style.textTransform).toBe("uppercase")
    } finally {
      style.remove()
    }
  })

  it("leaves the watermark casing alone when the title keeps its own", () => {
    const { container } = render(
      <SectionHeader title="Tickets" variant="snap" />,
    )

    const mark = container.querySelector<HTMLElement>(
      '[data-edgeos-part="checkout-watermark"]',
    )
    expect(mark?.style.textTransform).toBe("")
  })
})
