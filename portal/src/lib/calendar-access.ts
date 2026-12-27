import type { PopupPublic } from "@/client"

type WithCalendarAccess = Pick<PopupPublic, "calendar_access">

/** Open to anyone, which is what calendar apps need to subscribe to it. */
export function isCalendarPublic(
  popup: WithCalendarAccess | null | undefined,
): boolean {
  return (popup?.calendar_access ?? "public") === "public"
}

/**
 * Whether the calendar setting itself lets this person in, without also asking
 * for participation. The backend answers per person in `events_enabled`, which
 * covers the hosts and named guests of a restricted calendar.
 *
 * A public calendar grants nothing here: it is open to everyone at
 * `/[popupSlug]/calendar`, and the portal section stays with participants.
 */
export function isCalendarGranted(
  popup:
    | (WithCalendarAccess & Pick<PopupPublic, "events_enabled">)
    | null
    | undefined,
): boolean {
  return !!popup && !isCalendarPublic(popup) && (popup.events_enabled ?? true)
}
