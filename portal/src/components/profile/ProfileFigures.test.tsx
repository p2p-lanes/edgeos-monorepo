import "@/i18n/config"

import { cleanup, render, screen, within } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import type { HumanProfileStats } from "@/client"
import ProfileFigures from "./ProfileFigures"

vi.mock("@/providers/tenantProvider", () => ({
  useTenant: () => ({ tenant: { name: "Demo" } }),
}))

const stats = {
  popups: [],
  total_days: 0,
  events_attended: 0,
  events_hosted: 0,
  hosted_attendees_count: 0,
  top_event_theme: null,
  most_shared_attendees: [],
  most_active_attendees_of_hosted_events: [],
} satisfies HumanProfileStats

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

afterEach(cleanup)

describe("ProfileFigures", () => {
  it("counts every gathering as either attended or upcoming", () => {
    render(
      <ProfileFigures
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

    const figure = screen.getByText("Pop-ups attended")
      .parentElement as HTMLElement
    expect(within(figure).getByText("2")).toBeTruthy()
    expect(within(figure).getByText("+3 upcoming")).toBeTruthy()
  })

  it("leaves out a row of zeros for someone who has not been to anything", () => {
    const { container } = render(
      <ProfileFigures isLoading={false} stats={stats} />,
    )
    expect(container.innerHTML).toBe("")
  })

  it("only mentions hosting for people who host", () => {
    const { rerender } = render(
      <ProfileFigures
        isLoading={false}
        stats={{ ...stats, events_attended: 1 }}
      />,
    )
    expect(screen.queryByText("Calendar events hosted")).toBeNull()

    rerender(
      <ProfileFigures
        isLoading={false}
        stats={{ ...stats, events_hosted: 2, hosted_attendees_count: 7 }}
      />,
    )
    expect(screen.getByText("Calendar events hosted")).toBeTruthy()
    expect(screen.getByText("7 unique attendees")).toBeTruthy()
  })

  it("waits for the first gathering, which the list below already shows", () => {
    const { container } = render(
      <ProfileFigures
        isLoading={false}
        stats={{ ...stats, popups: [popup("future", false, "2099-01-01")] }}
      />,
    )
    expect(container.innerHTML).toBe("")
  })
})
