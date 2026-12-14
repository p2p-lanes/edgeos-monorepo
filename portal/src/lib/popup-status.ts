import type { PopupPublic } from "@/client"

type PopupStatusLike = Pick<PopupPublic, "status"> &
  Partial<Pick<PopupPublic, "effective_status">>

/**
 * The status the portal acts on. The API derives `effective_status` from the
 * stored `status`: an active gathering whose last day is over (in its own
 * timezone) reads as "ended". Falls back to `status` for payloads that do not
 * carry the derived value.
 */
export function popupEffectiveStatus(
  popup: PopupStatusLike,
): PopupPublic["status"] {
  return popup.effective_status ?? popup.status ?? "draft"
}

/** Whether the gathering is in ended (recap, read-only) mode. */
export function isPopupEnded(
  popup: PopupStatusLike | null | undefined,
): boolean {
  return !!popup && popupEffectiveStatus(popup) === "ended"
}
