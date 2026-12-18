import type { QueryClient, QueryKey } from "@tanstack/react-query"
import { dispatchAuthChange } from "@/hooks/useIsAuthenticated"

/**
 * Session transitions: every place that stores or drops the session token
 * goes through here, so the query cache never serves one person's data to
 * another.
 *
 * The cache remembers whose data it holds (the token's subject). Signing in
 * as someone else, or signing out, drops every query that can depend on who
 * is asking; only identity-independent ones survive. Signing in from an
 * anonymous cache keeps it: nothing in it belongs to anybody.
 */

const TOKEN_KEY = "token"

/** Owner of the cached data: a human id, null (anonymous), or not read yet. */
let cacheOwner: string | null | undefined

function readToken(): string | null {
  if (typeof window === "undefined") return null
  try {
    return window.localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

/**
 * The human a session token belongs to (its `sub`). The token is not
 * verified: this only labels the cache. An unreadable token yields a label of
 * its own, so it never matches anyone else.
 */
export function tokenSubject(token: string | null): string | null {
  if (!token) return null
  try {
    const payload = token.split(".")[1]
    if (!payload) return `opaque:${token}`
    const normalized = payload.replace(/-/g, "+").replace(/_/g, "/")
    const json = JSON.parse(atob(normalized)) as { sub?: unknown }
    return typeof json.sub === "string" && json.sub
      ? json.sub
      : `opaque:${token}`
  } catch {
    return `opaque:${token}`
  }
}

function currentOwner(): string | null {
  if (cacheOwner === undefined) cacheOwner = tokenSubject(readToken())
  return cacheOwner
}

/**
 * Whether a query's data can depend on who is signed in. Default-deny: only
 * the endpoints known to ignore the session are kept across a switch.
 */
export function isIdentityScopedQuery(queryKey: QueryKey): boolean {
  const [root, variant] = queryKey
  // Public: only the popup slug (no session read on the backend).
  if (root === "portal-primary-sales-flow") return false
  // Public popups list (X-Tenant-Id only).
  if (root === "popups" && variant === "public") return false
  return true
}

function dropIdentityData(client: QueryClient, refetchActive: boolean) {
  const filters = {
    predicate: (query: { queryKey: QueryKey }) =>
      isIdentityScopedQuery(query.queryKey),
  }
  // Reset (not just remove) when a new person is signed in, so screens on
  // view refetch with the new token instead of keeping the old result.
  if (refetchActive) void client.resetQueries(filters)
  else client.removeQueries(filters)
}

/**
 * Store a new session token. Drops the cached data first when it belonged to
 * somebody else.
 */
export function startSession(client: QueryClient, token: string) {
  const previous = currentOwner()
  const next = tokenSubject(token)
  window.localStorage.setItem(TOKEN_KEY, token)
  cacheOwner = next
  if (previous !== null && previous !== next) dropIdentityData(client, true)
  dispatchAuthChange()
}

/** Drop the session token and everything cached for that person. */
export function endSession(client: QueryClient) {
  window.localStorage.removeItem(TOKEN_KEY)
  cacheOwner = null
  dropIdentityData(client, false)
  dispatchAuthChange()
}

/**
 * Drop the token where the cache cannot be reached (a rejected token, a page
 * about to reload). The cache keeps its owner, so the next sign-in as
 * someone else still drops that person's data.
 */
export function discardSessionToken() {
  currentOwner()
  window.localStorage.removeItem(TOKEN_KEY)
}

/**
 * Another tab signed in or out: follow it. Wired to the `storage` event.
 */
export function syncSessionFromStorage(client: QueryClient) {
  const previous = currentOwner()
  const next = tokenSubject(readToken())
  if (previous === next) return
  cacheOwner = next
  if (previous !== null) dropIdentityData(client, next !== null)
  dispatchAuthChange()
}

/** Test helper: forget whose data the cache holds. */
export function resetSessionOwnerForTests() {
  cacheOwner = undefined
}
