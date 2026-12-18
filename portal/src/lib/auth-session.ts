// Type-only: the API client imports this module on the server too.
import type { QueryClient } from "@tanstack/react-query"
import { ApiError } from "@/client"

/** localStorage key of the signed-in person's access token. */
export const AUTH_TOKEN_KEY = "token"

export function readAuthToken(): string | null {
  if (typeof window === "undefined") return null
  return window.localStorage.getItem(AUTH_TOKEN_KEY)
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

/**
 * Drops what the cache holds for the previous person after the signed-in
 * identity changed (signed out, or another person signed in).
 *
 * Unlike `queryClient.clear()`, queries a mounted component is actively
 * reading keep their data until it is refetched with the new token. Blanking
 * them would also blank public data such as the gathering list or the
 * checkout runtime, which pages gate on with a loader: the checkout below
 * would unmount and mount again, and its mount-time actions (joining a group,
 * releasing a pending payment) would run again. Everything else is emptied:
 * cached queries nobody reads, and queries whose readers are disabled under
 * the new identity (personal queries after signing out).
 *
 * Call it after React has rendered the new identity, so disabled readers are
 * already disabled; `QueryProvider` does this when the stored token changes.
 */
export function resetQueriesForNewIdentity(queryClient: QueryClient) {
  const cache = queryClient.getQueryCache()
  for (const query of cache.findAll({ type: "inactive" })) {
    if (query.getObserversCount() === 0) cache.remove(query)
    // Notifies the disabled readers, so they render without the data.
    else query.reset()
  }
  // Cancels requests still in flight with the old token and refetches.
  void queryClient.invalidateQueries({ type: "active" })
}
