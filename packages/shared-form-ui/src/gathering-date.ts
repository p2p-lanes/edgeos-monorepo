/**
 * Gathering start/end dates are calendar days (`YYYY-MM-DD`). Returns local
 * midnight of the day as written, never converted between timezones. A
 * longer ISO value is accepted and only its date part is read.
 */
export function parseLocalDate(value?: string | null): Date | null {
  if (!value) return null
  const parts = /^(\d{4})-(\d{2})-(\d{2})(?:T|$)/.exec(value)
  if (!parts || Number.isNaN(Date.parse(value))) return null

  const year = Number(parts[1])
  const month = Number(parts[2]) - 1
  const day = Number(parts[3])
  // setFullYear, unlike the Date constructor, keeps years 0–99 as written.
  const date = new Date(0)
  date.setFullYear(year, month, day)
  date.setHours(0, 0, 0, 0)
  return date.getMonth() === month && date.getDate() === day ? date : null
}

/**
 * The `YYYY-MM-DD` day of a gathering date, or `null` when it is missing or
 * not a valid calendar date. Never goes through `new Date("YYYY-MM-DD")`,
 * which is UTC midnight and shifts the day in negative offsets.
 */
export function gatheringDayKey(value?: string | null): string | null {
  return value && parseLocalDate(value) ? value.slice(0, 10) : null
}

/**
 * The IANA timezone a gathering's calendar days are read in: its own, or UTC
 * when it has none or the runtime does not know it. The one place that
 * fallback is decided on the frontend, mirroring the backend.
 */
export function gatheringTimeZone(timeZone?: string | null): string {
  if (!timeZone) return "UTC"
  try {
    new Intl.DateTimeFormat("en-US", { timeZone })
    return timeZone
  } catch {
    return "UTC"
  }
}

/** The `YYYY-MM-DD` calendar day of `now` in `timeZone` (UTC when unset). */
export function todayKeyInTimeZone(
  timeZone?: string | null,
  now: Date = new Date(),
): string {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: gatheringTimeZone(timeZone),
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(now)
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((p) => p.type === type)?.value ?? ""
  return `${part("year").padStart(4, "0")}-${part("month")}-${part("day")}`
}

/** The `YYYY-MM-DD` calendar day of `now` in the browser's own timezone. */
export function localTodayKey(now: Date = new Date()): string {
  const y = String(now.getFullYear()).padStart(4, "0")
  const m = String(now.getMonth() + 1).padStart(2, "0")
  const d = String(now.getDate()).padStart(2, "0")
  return `${y}-${m}-${d}`
}

/**
 * Whether a gathering whose last day is `endDate` is over. The end date is
 * inclusive in the gathering's own timezone: it runs through that whole local
 * day and counts as ended only from the next local day on. Without an end
 * date it never ends by date.
 */
export function hasGatheringEnded(
  endDate?: string | null,
  timeZone?: string | null,
  now: Date = new Date(),
): boolean {
  const endKey = gatheringDayKey(endDate)
  return endKey !== null && endKey < todayKeyInTimeZone(timeZone, now)
}

/**
 * Whether a gathering whose first day is `startDate` has started: from the
 * start of that day in its own timezone on. Without a start date it has not
 * started by date.
 */
export function hasGatheringStarted(
  startDate?: string | null,
  timeZone?: string | null,
  now: Date = new Date(),
): boolean {
  const startKey = gatheringDayKey(startDate)
  return startKey !== null && startKey <= todayKeyInTimeZone(timeZone, now)
}
