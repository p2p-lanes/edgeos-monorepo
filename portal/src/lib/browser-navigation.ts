import { isDeparting } from "@/lib/auth-session"

/**
 * Sends the browser to `url`, unless the page is already leaving because the
 * signed-in person changed: a late response must not override that.
 */
export function navigateBrowser(url: string) {
  if (isDeparting()) return
  window.location.href = url
}
