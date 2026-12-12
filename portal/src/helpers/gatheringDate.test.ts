import {
  gatheringDayKey,
  gatheringTimeZone,
  hasGatheringEnded,
  hasGatheringStarted,
  localTodayKey,
  todayKeyInTimeZone,
} from "@edgeos/shared-form-ui/gathering-date"
import { describe, expect, it } from "vitest"

const at = (iso: string) => new Date(iso)
const BUENOS_AIRES = "America/Argentina/Buenos_Aires" // UTC-3
const TOKYO = "Asia/Tokyo" // UTC+9

describe("hasGatheringEnded", () => {
  it("is not ended at any time on its last day (no timezone: UTC)", () => {
    for (const time of ["00:00:00", "12:00:00", "23:59:59"]) {
      expect(
        hasGatheringEnded("2027-01-20", null, at(`2027-01-20T${time}Z`)),
      ).toBe(false)
    }
    expect(
      hasGatheringEnded("2027-01-20", undefined, at("2027-01-21T00:00:00Z")),
    ).toBe(true)
  })

  it("reads the last day in a negative-offset timezone", () => {
    // 23:00 on the 20th in Buenos Aires; UTC has already rolled over.
    const lateLastDay = at("2027-01-20T23:00:00-03:00")
    expect(hasGatheringEnded("2027-01-20", BUENOS_AIRES, lateLastDay)).toBe(
      false,
    )
    expect(hasGatheringEnded("2027-01-20", null, lateLastDay)).toBe(true)
    expect(
      hasGatheringEnded(
        "2027-01-20",
        BUENOS_AIRES,
        at("2027-01-21T00:00:00-03:00"),
      ),
    ).toBe(true)
  })

  it("reads the last day in a positive-offset timezone", () => {
    expect(
      hasGatheringEnded("2027-01-20", TOKYO, at("2027-01-20T23:00:00+09:00")),
    ).toBe(false)
    // 01:00 on the 21st in Tokyo is still the 20th in UTC.
    const nextDay = at("2027-01-21T01:00:00+09:00")
    expect(hasGatheringEnded("2027-01-20", TOKYO, nextDay)).toBe(true)
    expect(hasGatheringEnded("2027-01-20", "UTC", nextDay)).toBe(false)
  })

  it("never ends by date without a valid end date", () => {
    const now = at("2099-01-01T00:00:00Z")
    expect(hasGatheringEnded(null, TOKYO, now)).toBe(false)
    expect(hasGatheringEnded(undefined, TOKYO, now)).toBe(false)
    expect(hasGatheringEnded("not-a-date", TOKYO, now)).toBe(false)
  })

  it("reads only the day of a longer ISO value", () => {
    expect(
      hasGatheringEnded("2027-01-20T00:00:00Z", null, at("2027-01-20T18:00Z")),
    ).toBe(false)
  })
})

describe("hasGatheringStarted", () => {
  it("has started from the start of its first local day", () => {
    // 23:30 on the 9th in Buenos Aires is the 10th in UTC.
    const now = at("2027-01-09T23:30:00-03:00")
    expect(hasGatheringStarted("2027-01-10", BUENOS_AIRES, now)).toBe(false)
    expect(hasGatheringStarted("2027-01-10", null, now)).toBe(true)
    expect(
      hasGatheringStarted("2027-01-10", TOKYO, at("2027-01-10T00:00:00+09:00")),
    ).toBe(true)
    expect(hasGatheringStarted(null, TOKYO, now)).toBe(false)
  })
})

describe("timezone fallback and day keys", () => {
  it("falls back to UTC when the timezone is missing or unknown", () => {
    expect(gatheringTimeZone(null)).toBe("UTC")
    expect(gatheringTimeZone("")).toBe("UTC")
    expect(gatheringTimeZone("Not/AZone")).toBe("UTC")
    expect(gatheringTimeZone(TOKYO)).toBe(TOKYO)
    expect(todayKeyInTimeZone("Not/AZone", at("2027-01-20T23:30:00Z"))).toBe(
      "2027-01-20",
    )
  })

  it("reads the browser's local day without going through UTC", () => {
    expect(localTodayKey(new Date(2027, 0, 20, 23, 30))).toBe("2027-01-20")
    expect(localTodayKey(new Date(2027, 0, 21, 0, 15))).toBe("2027-01-21")
  })

  it("returns calendar days as written", () => {
    expect(gatheringDayKey("2027-01-20")).toBe("2027-01-20")
    expect(gatheringDayKey("2027-02-30")).toBeNull()
    expect(todayKeyInTimeZone(TOKYO, at("2027-01-20T16:00:00Z"))).toBe(
      "2027-01-21",
    )
  })
})
