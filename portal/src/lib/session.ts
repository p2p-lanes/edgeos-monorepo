import type { QueryKey } from "@tanstack/react-query"
import { dispatchAuthChange } from "@/hooks/useIsAuthenticated"

/**
 * Session transitions. Every place that stores or drops the session token
 * goes through here, and `QueryProvider` follows the result: each signed-in
 * person gets a query cache of their own (see `providers/queryProvider.tsx`),
 * so one person's data, or a late response to one of their requests, can
 * never reach the next person's screens.
 */

const TOKEN_KEY = "token"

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

/** Who the stored token belongs to right now: a human id, or null. */
export function readSessionOwner(): string | null {
  return tokenSubject(readToken())
}

/**
 * Whether a query's data can depend on who is signed in. Default-deny: only
 * the endpoints known to ignore the session may be carried into the next
 * person's cache.
 */
export function isIdentityScopedQuery(queryKey: QueryKey): boolean {
  const [root, variant] = queryKey
  // Public: only the popup slug (no session read on the backend).
  if (root === "portal-primary-sales-flow") return false
  // Public popups list (X-Tenant-Id only).
  if (root === "popups" && variant === "public") return false
  return true
}

const sessionListeners = new Set<() => void>()

/** Called after this tab stores or drops the token. */
export function subscribeSession(listener: () => void): () => void {
  sessionListeners.add(listener)
  return () => {
    sessionListeners.delete(listener)
  }
}

function notifySessionChange() {
  for (const listener of sessionListeners) listener()
  dispatchAuthChange()
}

/** Store a new session token. */
export function startSession(token: string) {
  window.localStorage.setItem(TOKEN_KEY, token)
  notifySessionChange()
}

/**
 * Sign out: drop the token. Everything cached for that person goes with
 * their query cache, and auth subscribers learn it at once. Also the answer
 * to a rejected token (401).
 */
export function endSession() {
  window.localStorage.removeItem(TOKEN_KEY)
  notifySessionChange()
}
