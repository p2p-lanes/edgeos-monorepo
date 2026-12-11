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
 * Today's calendar day in UTC as `YYYY-MM-DD`. Gatherings have no timezone of
 * their own, so "today" is the UTC day, as in the backend.
 */
export function todayUtcKey(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10)
}

/**
 * Whether a gathering whose last day is `endDate` is over. The end date is
 * inclusive: the gathering runs through that whole day and counts as ended
 * only from the next (UTC) day on. Without an end date it never ends by date.
 */
export function hasGatheringEnded(
  endDate?: string | null,
  now: Date = new Date(),
): boolean {
  const endKey = gatheringDayKey(endDate)
  return endKey !== null && endKey < todayUtcKey(now)
}

/**
 * Whether a gathering whose first day is `startDate` has started: from the
 * start of that (UTC) day on. Without a start date it has not started by date.
 */
export function hasGatheringStarted(
  startDate?: string | null,
  now: Date = new Date(),
): boolean {
  const startKey = gatheringDayKey(startDate)
  return startKey !== null && startKey <= todayUtcKey(now)
}
