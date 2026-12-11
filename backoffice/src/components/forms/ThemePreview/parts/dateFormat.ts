import { parseLocalDate } from "@edgeos/shared-form-ui/gathering-date"

const DATE_FORMATTER = new Intl.DateTimeFormat("en-US", {
  day: "numeric",
  month: "long",
  year: "numeric",
})

const parseDate = parseLocalDate

export function formatDateRange(
  start: string | null,
  end: string | null,
): string {
  const s = parseDate(start)
  const e = parseDate(end)
  if (s && e) return `${DATE_FORMATTER.format(s)} - ${DATE_FORMATTER.format(e)}`
  if (s) return DATE_FORMATTER.format(s)
  if (e) return DATE_FORMATTER.format(e)
  return "Dates TBD"
}

export function formatShortDate(iso: string | null): string {
  const d = parseDate(iso)
  if (!d) return "Coming soon"
  return DATE_FORMATTER.format(d)
}
