import type { PopupAdmin } from "@/client"

type PopupStatusLike = Pick<PopupAdmin, "status"> &
  Partial<Pick<PopupAdmin, "effective_status">>

/**
 * The status the portal acts on. The API derives `effective_status` from the
 * stored `status`: an active gathering whose last day is over (in its own
 * timezone) reads as "ended". The edit form keeps editing `status`.
 */
export function popupEffectiveStatus(
  popup: PopupStatusLike,
): PopupAdmin["status"] {
  return popup.effective_status ?? popup.status ?? "draft"
}

/** Stored as active, but the portal treats it as ended: its last day is over. */
export function isEndedByDate(popup: PopupStatusLike): boolean {
  return popup.status === "active" && popupEffectiveStatus(popup) === "ended"
}
