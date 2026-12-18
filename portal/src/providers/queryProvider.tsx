"use client"

import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query"
import { Fragment, type ReactNode, useEffect, useState } from "react"
import { ApiError } from "@/client"
import { staleTimes } from "@/lib/query-stale-times"
import { getAuthRedirectPath } from "@/lib/safe-return-to"
import {
  endSession,
  isIdentityScopedQuery,
  readSessionOwner,
  subscribeSession,
} from "@/lib/session"

/**
 * One query cache per session owner (a human id, or null when signed out).
 *
 * When the owner changes (sign-in as someone else, sign-out, a rejected
 * token, or another tab doing either) the provider opens a new QueryClient
 * and remounts the tree under it. Nothing personal is carried over, and
 * anything still in flight for the previous person (a query, a mutation and
 * its callbacks) can only write into the discarded client: every hook that
 * started it was bound to that client and is unmounted with it.
 *
 * Signing in from a signed-out cache keeps it (and the screen as it is, such
 * as a checkout mid-way): nothing in it belongs to anybody.
 */
interface SessionCache {
  /** Whose data the cache holds. Mutable only on a signed-out → signed-in step. */
  scope: { owner: string | null }
  client: QueryClient
  generation: number
}

function isPublicRoute(pathname: string) {
  return (
    pathname.startsWith("/checkout") ||
    pathname.startsWith("/groups/") ||
    pathname.startsWith("/r/") ||
    pathname.includes("/invite/")
  )
}

function handleApiError(scope: SessionCache["scope"], error: Error) {
  if (!(error instanceof ApiError) || error.status !== 401) return
  if (typeof window === "undefined") return
  // A late answer to a request made for a previous session says nothing
  // about the current one: never sign the next person out for it.
  if (scope.owner !== readSessionOwner()) return
  endSession()
  const { pathname, search, hash } = window.location
  const isAuthRoute = pathname === "/auth" || pathname.startsWith("/auth/")
  if (!isPublicRoute(pathname) && !isAuthRoute) {
    window.location.replace(getAuthRedirectPath(`${pathname}${search}${hash}`))
  }
}

export function makeSessionQueryClient(scope: SessionCache["scope"]) {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // Per-resource values live in the query options (see staleTimes).
        staleTime: staleTimes.default,
        retry: (failureCount, error) => {
          if (error instanceof ApiError && error.status === 401) return false
          return failureCount < 3
        },
      },
    },
    queryCache: new QueryCache({
      onError: (error) => handleApiError(scope, error),
    }),
    mutationCache: new MutationCache({
      onError: (error) => handleApiError(scope, error),
    }),
  })
}

function openSessionCache(
  owner: string | null,
  generation: number,
  previous: QueryClient | null,
): SessionCache {
  const scope = { owner }
  const client = makeSessionQueryClient(scope)
  // Only data that cannot depend on who asks crosses over.
  for (const query of previous?.getQueryCache().getAll() ?? []) {
    if (isIdentityScopedQuery(query.queryKey)) continue
    if (query.state.status !== "success") continue
    client.setQueryData(query.queryKey, query.state.data, {
      updatedAt: query.state.dataUpdatedAt,
    })
  }
  return { scope, client, generation }
}

/** The cache to use once the session owner is `owner`. */
export function followSessionOwner(
  current: SessionCache,
  owner: string | null,
): SessionCache {
  if (current.scope.owner === owner) return current
  if (current.scope.owner === null) {
    current.scope.owner = owner
    return current
  }
  return openSessionCache(owner, current.generation + 1, current.client)
}

export default function QueryProvider({ children }: { children: ReactNode }) {
  // The owner is read before any query runs, so the first change after load
  // (in this tab or another) is always seen as a change.
  const [session, setSession] = useState(() =>
    openSessionCache(readSessionOwner(), 0, null),
  )

  useEffect(() => {
    const follow = () =>
      setSession((current) => followSessionOwner(current, readSessionOwner()))
    const onStorage = (event: StorageEvent) => {
      if (event.key === null || event.key === "token") follow()
    }
    const unsubscribe = subscribeSession(follow)
    window.addEventListener("storage", onStorage)
    // A change between the first render and this effect has no event left.
    follow()
    return () => {
      unsubscribe()
      window.removeEventListener("storage", onStorage)
    }
  }, [])

  return (
    <QueryClientProvider client={session.client}>
      <Fragment key={session.generation}>{children}</Fragment>
    </QueryClientProvider>
  )
}
