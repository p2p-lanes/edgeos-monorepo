import { describe, expect, it } from "vitest"
import { isEndedByDate, popupEffectiveStatus } from "./popupStatus"

describe("popupEffectiveStatus", () => {
  it("shows an active gathering past its last day as ended", () => {
    expect(
      popupEffectiveStatus({ status: "active", effective_status: "ended" }),
    ).toBe("ended")
  })

  it("falls back to the stored status", () => {
    expect(popupEffectiveStatus({ status: "draft" })).toBe("draft")
    expect(
      popupEffectiveStatus({ status: "active", effective_status: null }),
    ).toBe("active")
  })
})

describe("isEndedByDate", () => {
  it("is true only for a stored active gathering past its last day", () => {
    expect(isEndedByDate({ status: "active", effective_status: "ended" })).toBe(
      true,
    )
    expect(
      isEndedByDate({ status: "active", effective_status: "active" }),
    ).toBe(false)
    // Ended by an organizer, not by date.
    expect(isEndedByDate({ status: "ended", effective_status: "ended" })).toBe(
      false,
    )
  })
})
