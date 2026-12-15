import { act, render, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

const gsapMock = vi.hoisted(() => ({
  fromTo: vi.fn(),
  set: vi.fn(),
  killTweensOf: vi.fn(),
}))
vi.mock("gsap", () => ({ default: gsapMock }))

let reportIntersection: (isIntersecting: boolean) => void = () => {}
class IntersectionObserverMock {
  constructor(callback: IntersectionObserverCallback) {
    reportIntersection = (isIntersecting) =>
      callback(
        [{ isIntersecting } as IntersectionObserverEntry],
        this as unknown as IntersectionObserver,
      )
  }
  observe() {}
  disconnect() {}
}

import SnapSection from "./SnapSection"

describe("SnapSection", () => {
  beforeEach(() => {
    vi.stubGlobal("IntersectionObserver", IntersectionObserverMock)
    for (const fn of Object.values(gsapMock)) fn.mockClear()
  })

  it("hides an off-screen section and animates it in once scrolled into", async () => {
    const { getByText } = render(
      <SnapSection id="tickets">
        <h2 data-section-title>Tickets</h2>
      </SnapSection>,
    )
    const title = getByText("Tickets")

    act(() => reportIntersection(false))
    // Hidden right away, whether or not gsap has arrived yet.
    expect(title.style.opacity).toBe("0")

    act(() => reportIntersection(true))
    await waitFor(() =>
      expect(gsapMock.fromTo).toHaveBeenCalledWith(
        title,
        { opacity: 0, x: -32 },
        expect.objectContaining({ opacity: 1, x: 0 }),
      ),
    )
  })

  it("leaves a section that starts on screen untouched", () => {
    const { getByText } = render(
      <SnapSection id="tickets">
        <h2 data-section-title>Tickets</h2>
      </SnapSection>,
    )

    act(() => reportIntersection(true))

    expect(getByText("Tickets").style.opacity).toBe("")
    expect(gsapMock.fromTo).not.toHaveBeenCalled()
  })
})
