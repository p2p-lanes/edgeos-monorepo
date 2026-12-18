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
  it("fires once per mouse hover, even when focus follows", () => {
    const onIntent = vi.fn()
    render(<Target onIntent={onIntent} />)
    const button = screen.getByRole("button")

    fireEvent.pointerEnter(button, { pointerType: "mouse" })
    fireEvent.focus(button)
    fireEvent.click(button)
    expect(onIntent).toHaveBeenCalledTimes(1)

    fireEvent.pointerLeave(button, { pointerType: "mouse" })
    fireEvent.pointerEnter(button, { pointerType: "mouse" })
    expect(onIntent).toHaveBeenCalledTimes(2)
  })

  it("fires once for a tap, in the order mobile Chromium sends its events", () => {
    const onIntent = vi.fn()
    render(<Target onIntent={onIntent} />)
    const button = screen.getByRole("button")

    fireEvent.pointerEnter(button, { pointerType: "touch" })
    fireEvent.touchStart(button)
    fireEvent.pointerLeave(button, { pointerType: "touch" })
    fireEvent.touchEnd(button)
    fireEvent.focus(button)
    fireEvent.click(button)

    expect(onIntent).toHaveBeenCalledTimes(1)
  })

  it("re-arms after a tap once focus moves away", () => {
    const onIntent = vi.fn()
    render(<Target onIntent={onIntent} />)
    const button = screen.getByRole("button")

    fireEvent.touchStart(button)
    fireEvent.pointerLeave(button)
    fireEvent.focus(button)
    fireEvent.blur(button)
    fireEvent.touchStart(button)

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
