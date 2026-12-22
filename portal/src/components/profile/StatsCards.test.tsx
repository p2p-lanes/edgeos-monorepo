import "@/i18n/config"

import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { HumanProfileStats } from "@/client"
import StatsCards from "./StatsCards"

vi.mock("@/providers/tenantProvider", () => ({
  useTenant: () => ({ tenant: { name: "Demo" } }),
}))

const stats = {
  popups: [],
  total_days: 0,
  events_attended: 1,
  events_hosted: 0,
  hosted_attendees_count: 0,
  top_event_theme: null,
  most_shared_attendees: [
    {
      human_id: "bob",
      name: "Bob Smith",
      picture_url: null,
      event_count: 1,
      shared_events: [
        {
          event_id: "breakfast",
          title: "AI Breakfast",
          start_time: "2026-12-20T09:00:00Z",
          timezone: "UTC",
        },
      ],
    },
  ],
  most_active_attendees_of_hosted_events: [],
} satisfies HumanProfileStats

// jsdom's fireEvent drops `pointerType`, so the event carries it explicitly.
function hover(
  type: "pointerover" | "pointerout",
  element: Element,
  pointerType: string,
) {
  const event = new MouseEvent(type, { bubbles: true })
  Object.defineProperty(event, "pointerType", { value: pointerType })
  fireEvent(element, event)
}
const enter = (element: Element, pointerType = "mouse") =>
  hover("pointerover", element, pointerType)
const leave = (element: Element) => hover("pointerout", element, "mouse")

const HOVER_CLOSE_WAIT_MS = 200

function renderCards() {
  const view = render(<StatsCards stats={stats} isLoading={false} />)
  const trigger = screen.getByRole("button", { name: /Bob Smith/ })
  return { ...view, trigger }
}

const wait = () => act(() => vi.advanceTimersByTime(HOVER_CLOSE_WAIT_MS))

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe("StatsCards shared events", () => {
  it("opens outside the page's scroll container so nothing can clip it", () => {
    const { container, trigger } = renderCards()
    expect(screen.queryByRole("dialog")).toBeNull()

    fireEvent.click(trigger)

    const dialog = screen.getByRole("dialog", { name: /Bob Smith/ })
    expect(within(dialog).getByText("AI Breakfast")).toBeTruthy()
    expect(container.contains(dialog)).toBe(false)
  })

  it("previews on hover and closes when the mouse leaves", () => {
    const { trigger } = renderCards()
    const input = document.body.appendChild(document.createElement("input"))
    input.focus()

    enter(trigger)
    const dialog = screen.getByRole("dialog")

    // Moving from the avatar into the list keeps it open.
    leave(trigger)
    enter(dialog)
    wait()
    expect(screen.queryByRole("dialog")).not.toBeNull()

    leave(dialog)
    wait()
    expect(screen.queryByRole("dialog")).toBeNull()

    // Neither opening nor closing the preview took the focus.
    expect(document.activeElement).toBe(input)
    input.remove()
  })

  it("stays open after a click until it is dismissed", () => {
    const { trigger } = renderCards()

    enter(trigger)
    fireEvent.click(trigger)
    leave(trigger)
    wait()
    expect(screen.queryByRole("dialog")).not.toBeNull()

    fireEvent.keyDown(document, { key: "Escape" })
    expect(screen.queryByRole("dialog")).toBeNull()
  })

  it("toggles on tap", () => {
    const { trigger } = renderCards()

    enter(trigger, "touch")
    expect(screen.queryByRole("dialog")).toBeNull()
    fireEvent.click(trigger)
    expect(screen.queryByRole("dialog")).not.toBeNull()
    fireEvent.click(trigger)
    expect(screen.queryByRole("dialog")).toBeNull()
  })
})

describe("StatsCards gatherings", () => {
  const popup = (
    popup_id: string,
    ended: boolean,
    start_date: string | null,
  ) => ({
    popup_id,
    popup_name: popup_id,
    start_date,
    end_date: null,
    timezone: "UTC",
    ended,
    total_days: 5,
  })

  it("counts every gathering as either attended or upcoming", () => {
    render(
      <StatsCards
        isLoading={false}
        stats={{
          ...stats,
          total_days: 10,
          popups: [
            popup("past", true, "2020-01-01"),
            popup("closed-undated", true, null),
            popup("running", false, "2020-01-01"),
            popup("undated", false, null),
            popup("future", false, "2099-01-01"),
          ],
        }}
      />,
    )

    const card = screen.getByText("Pop-ups attended")
      .parentElement as HTMLElement
    expect(within(card).getByText("2")).toBeTruthy()
    expect(within(card).getByText("+3 upcoming")).toBeTruthy()
  })
})
