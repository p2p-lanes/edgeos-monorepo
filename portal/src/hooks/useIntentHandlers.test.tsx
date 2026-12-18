import { fireEvent, render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import { useIntentHandlers } from "./useIntentHandlers"

function Target({ onIntent }: { onIntent?: () => void }) {
  return (
    <button type="button" {...useIntentHandlers(onIntent)}>
      Apply
    </button>
  )
}

describe("useIntentHandlers", () => {
  it("fires once per hover, even when touch and focus follow", () => {
    const onIntent = vi.fn()
    render(<Target onIntent={onIntent} />)
    const button = screen.getByRole("button")

    fireEvent.pointerEnter(button)
    fireEvent.touchStart(button)
    fireEvent.focus(button)
    expect(onIntent).toHaveBeenCalledTimes(1)

    fireEvent.pointerLeave(button)
    fireEvent.pointerEnter(button)
    expect(onIntent).toHaveBeenCalledTimes(2)
  })

  it.each([
    ["focus", fireEvent.focus],
    ["touch", fireEvent.touchStart],
  ])("fires on %s", (_, fire) => {
    const onIntent = vi.fn()
    render(<Target onIntent={onIntent} />)

    fire(screen.getByRole("button"))

    expect(onIntent).toHaveBeenCalledTimes(1)
  })

  it("adds no handlers without a callback", () => {
    render(<Target />)

    expect(() =>
      fireEvent.pointerEnter(screen.getByRole("button")),
    ).not.toThrow()
  })
})
