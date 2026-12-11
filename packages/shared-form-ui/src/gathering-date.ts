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
