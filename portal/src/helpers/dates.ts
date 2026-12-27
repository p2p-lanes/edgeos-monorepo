import { parseLocalDate } from "@edgeos/shared-form-ui/gathering-date"

const LOCALE_MAP: Record<string, string> = {
  en: "en-US",
  es: "es-ES",
  zh: "zh-CN",
  is: "is-IS",
}

function getLocale(): string {
  if (typeof window === "undefined") return "en-US"
  const lang = localStorage.getItem("portal_language") ?? "en"
  return LOCALE_MAP[lang] ?? "en-US"
}

const DEFAULT_DATE_FORMAT: Intl.DateTimeFormatOptions = {
  day: "numeric",
  month: "numeric",
  year: "numeric",
}

/**
 * Epoch milliseconds for a date string, or `null` when it is missing or
 * unparseable. Gatherings may have blank start/end dates, so callers that
 * compare or sort popup dates must handle `null` instead of feeding `NaN`
 * into comparisons.
 */
export const toTimestamp = (date?: string | null): number | null => {
  if (!date) return null
  const time = new Date(date).getTime()
  return Number.isNaN(time) ? null : time
}

/**
 * Sort comparator for optional dates: missing dates always go last,
 * regardless of direction.
 */
export const compareOptionalDates = (
  a: string | null | undefined,
  b: string | null | undefined,
  direction: "asc" | "desc" = "asc",
): number => {
  const timeA = toTimestamp(a)
  const timeB = toTimestamp(b)
  if (timeA === null && timeB === null) return 0
  if (timeA === null) return 1
  if (timeB === null) return -1
  return direction === "asc" ? timeA - timeB : timeB - timeA
}

/** Formats the UTC day of an order or payment timestamp. */
export const formatDate = (
  date?: string | null,
  formatString = DEFAULT_DATE_FORMAT,
) => {
  if (!date) return ""
  const instant = new Date(date)
  if (Number.isNaN(instant.getTime())) return ""
  return new Date(
    instant.getUTCFullYear(),
    instant.getUTCMonth(),
    instant.getUTCDate(),
  ).toLocaleDateString(getLocale(), formatString)
}

export const formatGatheringDate = (
  date?: string | null,
  formatString = DEFAULT_DATE_FORMAT,
) => parseLocalDate(date)?.toLocaleDateString(getLocale(), formatString) ?? ""

/**
 * Formats gathering calendar dates as "start - end", a single date if only
 * one is set, or "" if neither is set.
 */
export const formatDateRange = (
  startDate?: string | null,
  endDate?: string | null,
  formatString?: Intl.DateTimeFormatOptions,
) => {
  const start = formatGatheringDate(startDate, formatString)
  const end = formatGatheringDate(endDate, formatString)
  if (start && end) return `${start} - ${end}`
  return start || end
}

/**
 * Like `formatDateRange`, but leaves out what both dates share:
 * "May 14 – Jun 13, 2027".
 */
export const formatCompactDateRange = (
  startDate?: string | null,
  endDate?: string | null,
  formatString: Intl.DateTimeFormatOptions = DEFAULT_DATE_FORMAT,
) => {
  const start = parseLocalDate(startDate)
  const end = parseLocalDate(endDate)
  if (!start || !end || start > end) {
    return formatDateRange(startDate, endDate, formatString)
  }
  return new Intl.DateTimeFormat(getLocale(), formatString).formatRange(
    start,
    end,
  )
}
