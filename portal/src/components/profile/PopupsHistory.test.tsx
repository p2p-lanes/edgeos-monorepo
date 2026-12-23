import { render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { HumanProfileStatsPopup } from "@/client"
import PopupsHistory from "./PopupsHistory"

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

type TestApplication = {
  id: string
  popup_id: string
  status: string
  attendees: unknown[]
}
type TestPopup = {
  id: string
  name: string
  status?: string
  start_date: string | null
  end_date: string | null
  timezone?: string | null
  location?: string | null
}

const state = vi.hoisted(() => ({
  applications: [] as TestApplication[],
  popups: [] as TestPopup[],
}))

vi.mock("@/providers/applicationProvider", () => ({
  useApplication: () => ({ applications: state.applications }),
}))
vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({ getPopups: () => state.popups }),
}))

const historyPopup = (
  overrides: Partial<HumanProfileStatsPopup>,
): HumanProfileStatsPopup => ({
  popup_id: "popup",
  popup_name: "Gathering",
  start_date: "2099-01-01",
  end_date: "2099-01-07",
  timezone: "UTC",
  ended: false,
  total_days: 0,
  ...overrides,
})

beforeEach(() => {
  state.applications = [
    { id: "app-1", popup_id: "popup-1", status: "withdrawn", attendees: [] },
  ]
  state.popups = [
    {
      id: "popup-1",
      name: "Withdrawn gathering",
      start_date: "2099-07-01",
      end_date: "2099-07-07",
    },
  ]
})

afterEach(() => {
  vi.useRealTimers()
})

describe("PopupsHistory", () => {
  it("keeps an applied-to gathering upcoming through its last local day", () => {
    state.applications = [
      { id: "app-1", popup_id: "popup-1", status: "accepted", attendees: [] },
    ]
    state.popups = [
      {
        id: "popup-1",
        name: "Last day gathering",
        status: "active",
        start_date: "2027-01-10",
        end_date: "2027-01-20",
        timezone: "America/Argentina/Buenos_Aires",
      },
    ]

    vi.useFakeTimers({ toFake: ["Date"] })
    // 23:00 on the 20th in Buenos Aires; UTC has already rolled over.
    vi.setSystemTime(new Date("2027-01-21T02:00:00Z"))
    const { unmount } = render(<PopupsHistory popups={[]} />)
    expect(screen.getByText("Last day gathering")).toBeTruthy()
    unmount()

    vi.setSystemTime(new Date("2027-01-21T03:00:00Z"))
    render(<PopupsHistory popups={[]} />)
    expect(screen.queryByText("Last day gathering")).toBeNull()
  })

  it("lists a gathering held by ticket once, under the section the API puts it in", () => {
    state.applications = [
      { id: "app-1", popup_id: "ahead", status: "accepted", attendees: [] },
      { id: "app-2", popup_id: "ended", status: "accepted", attendees: [] },
    ]
    // Closed early by the organizer: its dates alone still look upcoming.
    state.popups = [
      {
        id: "ahead",
        name: "Ahead",
        start_date: "2099-07-01",
        end_date: "2099-07-07",
      },
      {
        id: "ended",
        name: "Ended early",
        start_date: "2099-05-01",
        end_date: "2099-05-07",
      },
    ]

    render(
      <PopupsHistory
        popups={[
          historyPopup({ popup_id: "ahead", popup_name: "Ahead" }),
          historyPopup({
            popup_id: "ended",
            popup_name: "Ended early",
            ended: true,
            total_days: 7,
          }),
          // Bought directly, so there is no application to find it through.
          historyPopup({ popup_id: "direct", popup_name: "Direct sale" }),
        ]}
      />,
    )

    expect(screen.getAllByText("Ahead")).toHaveLength(1)
    expect(screen.getAllByText("Ended early")).toHaveLength(1)
    expect(screen.getByText("Direct sale")).toBeTruthy()
    expect(screen.getByText("status.application_approved")).toBeTruthy()
    expect(screen.getByText("status.upcoming")).toBeTruthy()
    // Only the ended one shows days attended.
    expect(screen.getAllByText("profile.days_attended")).toHaveLength(1)
  })

  it("shows where a gathering is even when the person has only applied", () => {
    state.popups = [{ ...state.popups[0], location: "hudson, New York" }]

    render(<PopupsHistory popups={[]} />)

    expect(screen.getByText("Hudson, New York")).toBeTruthy()
  })

  it("shows the application that got furthest when there are several", () => {
    state.applications = [
      { id: "app-1", popup_id: "popup-1", status: "rejected", attendees: [] },
      { id: "app-2", popup_id: "popup-1", status: "in review", attendees: [] },
      { id: "app-3", popup_id: "popup-1", status: "draft", attendees: [] },
    ]

    render(<PopupsHistory popups={[]} />)

    expect(screen.getAllByText("Withdrawn gathering")).toHaveLength(1)
    expect(screen.getByText("status.application_submitted")).toBeTruthy()
  })

  it.each([
    ["rejected", "status.rejected"],
    ["pending_fee", "status.pending_fee"],
  ])("labels a %s application instead of calling it upcoming", (status, label) => {
    state.applications = [
      { id: "app-1", popup_id: "popup-1", status, attendees: [] },
    ]

    render(<PopupsHistory popups={[]} />)

    expect(screen.getByText(label)).toBeTruthy()
    expect(screen.queryByText("status.upcoming")).toBeNull()
  })

  it("does not claim zero days for a gathering without ticket records", () => {
    state.applications = []
    render(
      <PopupsHistory
        popups={[historyPopup({ popup_name: "Imported", ended: true })]}
      />,
    )

    expect(screen.getByText("Imported")).toBeTruthy()
    expect(screen.queryByText("profile.days_attended")).toBeNull()
  })

  it("labels a withdrawn application as withdrawn instead of upcoming", () => {
    render(<PopupsHistory popups={[]} />)
    expect(screen.getByText("Withdrawn gathering")).toBeTruthy()
    expect(screen.getByText("status.withdrawn")).toBeTruthy()
    expect(screen.queryByText("status.upcoming")).toBeNull()
    expect(screen.queryByText("status.application_approved")).toBeNull()
    expect(screen.queryByText("profile.no_upcoming_events")).toBeNull()
  })

  it("lists an upcoming gathering without dates and hides its date line", () => {
    state.applications = [
      { id: "app-1", popup_id: "popup-1", status: "accepted", attendees: [] },
      { id: "app-2", popup_id: "popup-2", status: "accepted", attendees: [] },
    ]
    state.popups = [
      {
        id: "popup-2",
        name: "Undated gathering",
        status: "active",
        start_date: null,
        end_date: null,
      },
      {
        id: "popup-1",
        name: "Dated gathering",
        status: "active",
        start_date: "2099-07-01",
        end_date: "2099-07-07",
      },
    ]

    const { container } = render(<PopupsHistory popups={[]} />)

    const names = screen
      .getAllByRole("heading", { level: 3 })
      .map((heading) => heading.textContent)
    // Gatherings without dates sort after dated ones.
    expect(names).toEqual(["Dated gathering", "Undated gathering"])
    expect(container.textContent).not.toContain("Invalid Date")
    expect(screen.getAllByText(/2099/)).toHaveLength(1)
  })

  it("does not list an undated gathering the organizer already ended", () => {
    state.applications = [
      { id: "app-1", popup_id: "popup-1", status: "accepted", attendees: [] },
    ]
    state.popups = [
      {
        id: "popup-1",
        name: "Ended gathering",
        status: "ended",
        start_date: null,
        end_date: null,
      },
    ]

    render(<PopupsHistory popups={[]} />)

    expect(screen.queryByText("Ended gathering")).toBeNull()
    expect(screen.getByText("profile.no_upcoming_events")).toBeTruthy()
  })

  it("shows past gatherings without rendering Invalid Date for a missing start date", () => {
    state.applications = []
    const { container } = render(
      <PopupsHistory
        popups={[
          {
            popup_id: "past-1",
            popup_name: "Past gathering",
            start_date: null,
            end_date: "2020-01-10",
            timezone: "UTC",
            ended: true,
            total_days: 3,
          },
        ]}
      />,
    )

    expect(screen.getByText("Past gathering")).toBeTruthy()
    expect(container.textContent).not.toContain("Invalid Date")
    expect(screen.getByText(/2020/)).toBeTruthy()
  })

  it("starts both lists from the gathering closest to today", () => {
    state.applications = []
    render(
      <PopupsHistory
        popups={[
          historyPopup({ popup_name: "Later", start_date: "2099-05-01" }),
          historyPopup({ popup_name: "Next", start_date: "2099-02-01" }),
          historyPopup({
            popup_id: "old",
            popup_name: "Oldest",
            start_date: "2019-01-01",
            ended: true,
          }),
          historyPopup({
            popup_id: "recent",
            popup_name: "Latest",
            start_date: "2025-01-01",
            ended: true,
          }),
        ].map((popup, index) => ({ ...popup, popup_id: `p${index}` }))}
      />,
    )

    expect(
      screen
        .getAllByRole("heading", { level: 3 })
        .map((heading) => heading.textContent),
    ).toEqual(["Next", "Later", "Latest", "Oldest"])
  })

  it("does not say there is nothing upcoming while it is still loading", () => {
    state.applications = []
    render(<PopupsHistory popups={[]} isLoading />)
    expect(screen.queryByText("profile.no_upcoming_events")).toBeNull()
  })
})
