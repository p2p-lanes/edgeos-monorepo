import type { CalendarAccess } from "@/client"

/** From widest to narrowest, as the backend applies them. */
export const CALENDAR_ACCESS_OPTIONS: {
  value: CalendarAccess
  label: string
  description: string
}[] = [
  {
    value: "public",
    label: "Anyone",
    description: "Anyone can see the calendar, signed in or not.",
  },
  {
    value: "signed_in",
    label: "Signed-in users",
    description: "Anyone with an account in your organization.",
  },
  {
    value: "accepted",
    label: "Accepted applicants",
    description: "People with an accepted application or a ticket.",
  },
  {
    value: "ticket",
    label: "Ticket holders",
    description: "Only people with a ticket.",
  },
  {
    value: "closed",
    label: "Nobody (closed)",
    description:
      "The calendar is hidden in the portal and stays available here.",
  },
]

export function calendarAccessDescription(value: CalendarAccess): string {
  return (
    CALENDAR_ACCESS_OPTIONS.find((option) => option.value === value)
      ?.description ?? ""
  )
}
