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
import ProfilePeople from "./ProfilePeople"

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

function renderPeople() {
  const view = render(<ProfilePeople stats={stats} />)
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

describe("ProfilePeople shared events", () => {
  it("opens outside the page's scroll container so nothing can clip it", () => {
    const { container, trigger } = renderPeople()
    expect(screen.queryByRole("dialog")).toBeNull()

    fireEvent.click(trigger)

    const dialog = screen.getByRole("dialog", { name: /Bob Smith/ })
    expect(within(dialog).getByText("AI Breakfast")).toBeTruthy()
    expect(container.contains(dialog)).toBe(false)
  })

  it("previews on hover and closes when the mouse leaves", () => {
    const { trigger } = renderPeople()
    const input = document.body.appendChild(document.createElement("input"))
    input.focus()

    enter(trigger)
    const dialog = screen.getByRole("dialog")

    // Moving from the person into the list keeps it open.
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
    const { trigger } = renderPeople()

    enter(trigger)
    fireEvent.click(trigger)
    leave(trigger)
    wait()
    expect(screen.queryByRole("dialog")).not.toBeNull()

    fireEvent.keyDown(document, { key: "Escape" })
    expect(screen.queryByRole("dialog")).toBeNull()
  })

  it("toggles on tap", () => {
    const { trigger } = renderPeople()

    enter(trigger, "touch")
    expect(screen.queryByRole("dialog")).toBeNull()
    fireEvent.click(trigger)
    expect(screen.queryByRole("dialog")).not.toBeNull()
    fireEvent.click(trigger)
    expect(screen.queryByRole("dialog")).toBeNull()
  })
})

describe("ProfilePeople lists", () => {
  it("renders nothing for someone without calendar activity", () => {
    const { container } = render(
      <ProfilePeople stats={{ ...stats, most_shared_attendees: [] }} />,
    )
    expect(container.innerHTML).toBe("")
  })

  it("lists who attends the events this person hosts", () => {
    render(
      <ProfilePeople
        stats={{
          ...stats,
          most_active_attendees_of_hosted_events: [
            { human_id: "ana", name: "Ana Paz", event_count: 2 },
          ],
        }}
      />,
    )
    expect(screen.getByText("People attending your hosted events")).toBeTruthy()
    expect(screen.getByText("Ana Paz")).toBeTruthy()
    // There is no list of events to open for them.
    expect(screen.getAllByRole("button")).toHaveLength(1)
  })
})
