/** Gathering start/end dates use the calendar day written in the API value. */
export function parseLocalDate(value?: string | null): Date | null {
  if (!value) return null
  const parts = /^(\d{4})-(\d{2})-(\d{2})(?:T|$)/.exec(value)
  if (!parts || Number.isNaN(Date.parse(value))) return null

  const year = Number(parts[1])
  const month = Number(parts[2]) - 1
  const day = Number(parts[3])
  // The numeric Date constructor treats years 0–99 as 1900–1999.
  const date = new Date(year < 100 ? year + 400 : year, month, day)
  if (year < 100) date.setFullYear(year)
  return date.getMonth() === month && date.getDate() === day ? date : null
}
