import { ApiError } from "@/client"
import { getAuthRedirectPath } from "@/lib/safe-return-to"

// The query cache is in memory and not keyed by person. Rather than reset it
// in place (in-flight requests, mutation callbacks and on-screen data of the
// previous person would survive), any change of signed-in person outside an
// explicit logout reloads the page. Signing in from anonymous is not a change:
// nothing personal is cached yet, so the checkout's first verification
// continues in place.

/** localStorage key of the signed-in person's access token. */
export const AUTH_TOKEN_KEY = "token"

/** Window event telling this tab's subscribers that the token changed. */
export const AUTH_CHANGE_EVENT = "auth-change"

export function readAuthToken(): string | null {
  if (typeof window === "undefined") return null
  return window.localStorage.getItem(AUTH_TOKEN_KEY)
}

export function notifyAuthChange() {
  window.dispatchEvent(new Event(AUTH_CHANGE_EVENT))
}

/**
 * Stores the token of a person who just signed in. Replacing a different
 * person's token reloads the page and returns true; the caller should stop
 * there. Otherwise subscribers are notified and it returns false.
 */
export function setAuthToken(token: string): boolean {
  const previous = readAuthToken()
  window.localStorage.setItem(AUTH_TOKEN_KEY, token)
  if (previous !== null && previous !== token) {
    window.location.reload()
    return true
  }
  notifyAuthChange()
  return false
}

/**
 * Removes the token. What follows:
 * - "reload" (default): the caller stays on this URL, so ending a session
 *   reloads the page. Returns true when it did.
 * - "notify": the caller navigates within the app itself (logout).
 * - "none": the caller is about to load another page; telling subscribers
 *   would only re-render the page being left.
 */
export function clearAuthToken(
  then: "reload" | "notify" | "none" = "reload",
): boolean {
  const previous = readAuthToken()
  window.localStorage.removeItem(AUTH_TOKEN_KEY)
  if (then === "none") return false
  if (then === "reload" && previous !== null) {
    window.location.reload()
    return true
  }
  notifyAuthChange()
  return false
}

/** Routes that work signed out; anything else needs a session. */
export function isPrivateRoute(pathname: string): boolean {
  const isPublicRoute =
    pathname.startsWith("/checkout") ||
    pathname.startsWith("/groups/") ||
    pathname.startsWith("/r/") ||
    pathname.includes("/invite/")
  const isAuthRoute = pathname === "/auth" || pathname.startsWith("/auth/")
  return !isPublicRoute && !isAuthRoute
}

/** The login page, returning to where the visitor is now. */
export function authRedirectFromHere(): string {
  const { pathname, search, hash } = window.location
  return getAuthRedirectPath(`${pathname}${search}${hash}`)
}

/**
 * Reacts to another tab changing the token. Removing or replacing a token
 * means another person (or nobody) is signed in now: a private page goes to
 * login, anything else reloads. A first sign-in changes nobody's data.
 */
export function handleTokenChangedInAnotherTab(event: StorageEvent) {
  if (event.key !== AUTH_TOKEN_KEY) return
  if (event.oldValue === null || event.oldValue === event.newValue) return
  if (event.newValue === null && isPrivateRoute(window.location.pathname)) {
    window.location.assign(authRedirectFromHere())
  } else {
    window.location.reload()
  }
}

// The token each API request was sent with, keyed by the request options
// object the generated client passes to `OpenAPI.TOKEN` and later attaches to
// any `ApiError` as `error.request`.
const requestTokens = new WeakMap<object, string | null>()

export function rememberRequestToken(request: object, token: string | null) {
  requestTokens.set(request, token || null)
}

/**
 * Whether a 401 belongs to the session signed in now. A late response to a
 * request sent with an older token, or with none, says nothing about the
 * current session and must not sign it out.
 */
export function isCurrentSessionUnauthorized(error: unknown): boolean {
  if (!(error instanceof ApiError) || error.status !== 401) return false
  const sentWith = requestTokens.get(error.request) ?? null
  return sentWith !== null && sentWith === readAuthToken()
}
