import { ApiError } from "@/client"
import { getAuthRedirectPath } from "@/lib/safe-return-to"

// The query cache is in memory and not keyed by person, so each loaded page
// (document) belongs to one session. It keeps the token it was loaded with in
// memory and the API client only ever sends that one. When another person (or
// nobody) is signed in, the document leaves with a full page load: from the
// moment the change is detected it is "departing", every request it tries
// fails without reaching the network, and it writes nothing more to storage.
// Promises, effects and mutation callbacks still running until the page
// unloads therefore can't act on the new session with the old one's data.
//
// Signing in from anonymous is not a change: nothing personal is cached yet,
// so the document adopts the token and, for example, the checkout's first
// verification continues in place.

/** localStorage key of the signed-in person's access token. */
export const AUTH_TOKEN_KEY = "token"

/** Window event telling this document's subscribers that the token changed. */
export const AUTH_CHANGE_EVENT = "auth-change"

interface DocumentSession {
  token: string | null
  departing: boolean
}

// Lives on the global object (one per document in the browser) so the test
// setup can reset it between tests without importing this module.
const SESSION_KEY = Symbol.for("edgeos.portal.authSession")

function readStoredToken(): string | null {
  return window.localStorage.getItem(AUTH_TOKEN_KEY)
}

function documentSession(): DocumentSession {
  // Never cached on the server: the global there is shared across requests.
  if (typeof window === "undefined") return { token: null, departing: false }
  const scope = globalThis as { [SESSION_KEY]?: DocumentSession }
  scope[SESSION_KEY] ??= { token: readStoredToken(), departing: false }
  return scope[SESSION_KEY]
}

/** Thrown for requests attempted while the page is leaving. */
export class SessionEndedError extends Error {
  constructor() {
    super("The signed-in session changed; this page is reloading.")
    this.name = "SessionEndedError"
  }
}

type Departure = "reload" | { assign: string } | { replace: string }

function depart(departure: Departure) {
  const session = documentSession()
  if (session.departing) return
  session.departing = true
  if (departure === "reload") window.location.reload()
  else if ("assign" in departure) window.location.assign(departure.assign)
  else window.location.replace(departure.replace)
}

export function notifyAuthChange() {
  window.dispatchEvent(new Event(AUTH_CHANGE_EVENT))
}

/** Pages the portal's `Authentication` guard protects (app/portal/layout). */
export function isGuardedRoute(pathname: string): boolean {
  return pathname === "/portal" || pathname.startsWith("/portal/")
}

/** The login page, returning to where the visitor is now. */
export function authRedirectFromHere(): string {
  const { pathname, search, hash } = window.location
  return getAuthRedirectPath(`${pathname}${search}${hash}`)
}

/**
 * Compares this document's token with the stored one, which another tab may
 * have changed (the `storage` event can arrive after the write). A first
 * sign-in is adopted; anything else makes the page leave: a guarded page goes
 * to login when signed out, any other page reloads.
 */
export function syncWithStoredToken() {
  if (typeof window === "undefined") return
  const session = documentSession()
  if (session.departing) return
  const stored = readStoredToken()
  if (stored === session.token) return
  if (session.token === null) {
    session.token = stored
    notifyAuthChange()
    return
  }
  depart(
    stored === null && isGuardedRoute(window.location.pathname)
      ? { assign: authRedirectFromHere() }
      : "reload",
  )
}

/**
 * `pageshow` listener. A page restored from the back/forward cache (e.g. Back
 * after logging out) keeps its memory: one that was leaving reloads, any other
 * re-checks the stored token in case someone else signed in meanwhile.
 */
export function handlePageShow(event: PageTransitionEvent) {
  if (!event.persisted) return
  if (isDeparting()) window.location.reload()
  else syncWithStoredToken()
}

/** `storage` listener: another tab wrote to localStorage. */
export function handleStorageChange(event: StorageEvent) {
  // A null key means the other tab cleared all of localStorage.
  if (event.key === AUTH_TOKEN_KEY || event.key === null) syncWithStoredToken()
}

/** This document's token, or null when signed out. */
export function readSessionToken(): string | null {
  return documentSession().token
}

export function isDeparting(): boolean {
  return documentSession().departing
}

/**
 * Whether the session `startedWith` belonged to is still this document's, so
 * a result obtained for it may still be acted on.
 */
export function isSessionStillCurrent(startedWith: string | null): boolean {
  syncWithStoredToken()
  return !isDeparting() && readSessionToken() === startedWith
}

/**
 * The token for an API request: this document's, never a newer one written
 * by another tab. Throws `SessionEndedError` once the page is leaving.
 */
export function tokenForRequest(): string | null {
  if (typeof window === "undefined") return null
  syncWithStoredToken()
  if (isDeparting()) throw new SessionEndedError()
  return readSessionToken()
}

/**
 * Stores the token of a person who just signed in. Returns true when the page
 * is leaving instead (it replaced another person's token, or was already
 * leaving); the caller should stop there.
 */
export function setAuthToken(token: string): boolean {
  syncWithStoredToken()
  const session = documentSession()
  if (session.departing) return true
  window.localStorage.setItem(AUTH_TOKEN_KEY, token)
  if (session.token !== null && session.token !== token) {
    depart("reload")
    return true
  }
  session.token = token
  notifyAuthChange()
  return false
}

/**
 * Removes the token and leaves the page so nothing cached for the person
 * survives: by default it reloads the current URL; logout and the 401 handler
 * name where to go. Returns true when the page is leaving. Without a session
 * and the default departure there is nothing to drop: it only notifies
 * subscribers and returns false.
 */
export function clearAuthToken(departure: Departure = "reload"): boolean {
  // Another tab may have stored someone else's token: never remove theirs.
  syncWithStoredToken()
  const session = documentSession()
  if (session.departing) return true
  const hadSession = session.token !== null
  window.localStorage.removeItem(AUTH_TOKEN_KEY)
  if (!hadSession && departure === "reload") {
    notifyAuthChange()
    return false
  }
  depart(departure)
  return true
}

// The token each API request was sent with, keyed by the request options
// object the generated client passes to `OpenAPI.TOKEN` and later attaches to
// any `ApiError` as `error.request`.
const requestTokens = new WeakMap<object, string | null>()

export function rememberRequestToken(request: object, token: string | null) {
  requestTokens.set(request, token || null)
}

/**
 * Whether a 401 belongs to this document's current session. A late response
 * to a request sent with an older token, or with none, says nothing about it
 * and must not sign it out; nor does anything once the page is leaving.
 */
export function isCurrentSessionUnauthorized(error: unknown): boolean {
  if (!(error instanceof ApiError) || error.status !== 401) return false
  if (isDeparting()) return false
  const sentWith = requestTokens.get(error.request) ?? null
  return sentWith !== null && sentWith === readSessionToken()
}
