import {
  gatheringDayKey,
  hasGatheringEnded,
  hasGatheringStarted,
  todayUtcKey,
} from "@edgeos/shared-form-ui/gathering-date"
import { describe, expect, it } from "vitest"

const utc = (iso: string) => new Date(iso)

describe("hasGatheringEnded", () => {
  it("is not ended at any time on its last day", () => {
    for (const time of ["00:00:00", "12:00:00", "23:59:59"]) {
      expect(hasGatheringEnded("2027-01-20", utc(`2027-01-20T${time}Z`))).toBe(
        false,
      )
    }
  })

  it("is ended once its end date was yesterday", () => {
    expect(hasGatheringEnded("2027-01-20", utc("2027-01-21T00:00:00Z"))).toBe(
      true,
    )
  })

  it("compares the UTC day, not the local midnight of the parsed date", () => {
    // 22:00 on the 20th at UTC-5 is already the 21st in UTC.
    expect(
      hasGatheringEnded("2027-01-20", utc("2027-01-20T22:00:00-05:00")),
    ).toBe(true)
    expect(
      hasGatheringEnded("2027-01-20", utc("2027-01-20T23:00:00+05:00")),
    ).toBe(false)
  })

  it("never ends by date without a valid end date", () => {
    const now = utc("2099-01-01T00:00:00Z")
    expect(hasGatheringEnded(null, now)).toBe(false)
    expect(hasGatheringEnded(undefined, now)).toBe(false)
    expect(hasGatheringEnded("not-a-date", now)).toBe(false)
  })

  it("reads only the day of a longer ISO value", () => {
    expect(
      hasGatheringEnded("2027-01-20T00:00:00Z", utc("2027-01-20T18:00:00Z")),
    ).toBe(false)
  })
})

describe("hasGatheringStarted", () => {
  it("has started from the start of its first day", () => {
    expect(hasGatheringStarted("2027-01-10", utc("2027-01-10T00:00:00Z"))).toBe(
      true,
    )
    expect(hasGatheringStarted("2027-01-10", utc("2027-01-09T23:59:59Z"))).toBe(
      false,
    )
    expect(hasGatheringStarted(null, utc("2027-01-10T00:00:00Z"))).toBe(false)
  })
})

describe("gatheringDayKey and todayUtcKey", () => {
  it("returns calendar days as written", () => {
    expect(gatheringDayKey("2027-01-20")).toBe("2027-01-20")
    expect(gatheringDayKey("2027-02-30")).toBeNull()
    expect(todayUtcKey(utc("2027-01-20T23:30:00-03:00"))).toBe("2027-01-21")
  })
})
