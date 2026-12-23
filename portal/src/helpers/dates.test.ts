import { describe, expect, it } from "vitest"
import {
  compareOptionalDates,
  formatCompactDateRange,
  formatDate,
  formatDateRange,
  toTimestamp,
} from "./dates"

const LONG: Intl.DateTimeFormatOptions = {
  day: "numeric",
  month: "long",
  year: "numeric",
}

describe("toTimestamp", () => {
  it("returns null for missing or unparseable dates", () => {
    expect(toTimestamp(null)).toBeNull()
    expect(toTimestamp(undefined)).toBeNull()
    expect(toTimestamp("")).toBeNull()
    expect(toTimestamp("not-a-date")).toBeNull()
  })

  it("returns epoch milliseconds for valid dates", () => {
    expect(toTimestamp("2026-06-15T00:00:00Z")).toBe(Date.UTC(2026, 5, 15))
  })
})

describe("formatDate", () => {
  it("returns an empty string instead of Invalid Date", () => {
    expect(formatDate(null, LONG)).toBe("")
    expect(formatDate(undefined, LONG)).toBe("")
    expect(formatDate("", LONG)).toBe("")
    expect(formatDate("not-a-date", LONG)).toBe("")
  })

  it("formats the calendar date of a valid value", () => {
    expect(formatDate("2026-06-15T09:00:00Z", LONG)).toBe("June 15, 2026")
  })

  it("uses the UTC day of an instant for payment and order dates", () => {
    expect(formatDate("2027-05-14T00:00:00+05:30", LONG)).toBe("May 13, 2027")
  })
})

describe("formatDateRange", () => {
  it("returns an empty string when neither date is set", () => {
    expect(formatDateRange(null, null, LONG)).toBe("")
    expect(formatDateRange("", undefined, LONG)).toBe("")
  })

  it("returns the single date when only one side is set", () => {
    expect(formatDateRange("2027-05-14T00:00:00", null, LONG)).toBe(
      "May 14, 2027",
    )
    expect(formatDateRange(null, "2027-06-13T00:00:00", LONG)).toBe(
      "June 13, 2027",
    )
  })

  it.each([
    "",
    "Z",
    "+05:30",
  ])("keeps the calendar days of gathering timestamps (suffix %j)", (suffix) => {
    expect(
      formatDateRange(
        `2027-05-14T00:00:00${suffix}`,
        `2027-06-13T00:00:00${suffix}`,
        LONG,
      ),
    ).toBe("May 14, 2027 - June 13, 2027")
  })

  it("keeps plain calendar dates as written", () => {
    expect(formatDateRange("2027-05-14", "2027-06-13", LONG)).toBe(
      "May 14, 2027 - June 13, 2027",
    )
  })

  it("ignores an invalid calendar date", () => {
    expect(formatDateRange("2027-02-29T00:00:00", null, LONG)).toBe("")
  })
})

describe("formatCompactDateRange", () => {
  // Intl separates range parts with thin spaces.
  const compact = (start?: string | null, end?: string | null) =>
    formatCompactDateRange(start, end, LONG).replace(/\s/g, " ")

  it("writes what both dates share only once", () => {
    expect(compact("2027-05-14T00:00:00Z", "2027-06-13T00:00:00Z")).toBe(
      "May 14 – June 13, 2027",
    )
    expect(compact("2027-08-01", "2027-08-28")).toBe("August 1 – 28, 2027")
    expect(compact("2027-12-28", "2028-01-03")).toBe(
      "December 28, 2027 – January 3, 2028",
    )
    expect(compact("2027-05-14", "2027-05-14")).toBe("May 14, 2027")
  })

  it("falls back to the plain range when there is nothing to compact", () => {
    expect(compact(null, null)).toBe("")
    expect(compact("2027-05-14", null)).toBe("May 14, 2027")
    expect(compact("2027-06-13", "2027-05-14")).toBe(
      "June 13, 2027 - May 14, 2027",
    )
  })
})

describe("compareOptionalDates", () => {
  const dates = [null, "2026-06-20", "", "2026-01-01", "not-a-date"]

  it("treats undefined as a missing date", () => {
    expect(compareOptionalDates(undefined, "2026-01-01")).toBe(1)
    expect(compareOptionalDates("2026-01-01", undefined, "desc")).toBe(-1)
    expect(compareOptionalDates(undefined, null)).toBe(0)
  })

  it("sorts ascending with missing dates last", () => {
    expect([...dates].sort((a, b) => compareOptionalDates(a, b))).toEqual([
      "2026-01-01",
      "2026-06-20",
      null,
      "",
      "not-a-date",
    ])
  })

  it("sorts descending with missing dates still last", () => {
    expect(
      [...dates].sort((a, b) => compareOptionalDates(a, b, "desc")),
    ).toEqual(["2026-06-20", "2026-01-01", null, "", "not-a-date"])
  })
})
