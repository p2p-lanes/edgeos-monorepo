"use client"

import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query"
import { type ReactNode, useEffect, useRef, useState } from "react"
import { ApiError } from "@/client"
import { dispatchAuthChange, useAuthToken } from "@/hooks/useIsAuthenticated"
import {
  AUTH_TOKEN_KEY,
  isCurrentSessionUnauthorized,
  resetQueriesForNewIdentity,
} from "@/lib/auth-session"
import { getAuthRedirectPath } from "@/lib/safe-return-to"

function handleApiError(error: Error) {
  if (error instanceof ApiError && error.status === 401) {
    if (typeof window !== "undefined") {
      // A 401 for a request sent with an older token, or with none, is not
      // about whoever is signed in now.
      if (!isCurrentSessionUnauthorized(error)) return
      localStorage.removeItem(AUTH_TOKEN_KEY)
      // QueryProvider drops the signed-out person's cached data on this.
      dispatchAuthChange()
      const { pathname, search, hash } = window.location
      const isPublicRoute =
        pathname.startsWith("/checkout") ||
        pathname.startsWith("/groups/") ||
        pathname.startsWith("/r/") ||
        pathname.includes("/invite/")
      const isAuthRoute = pathname === "/auth" || pathname.startsWith("/auth/")
      if (!isPublicRoute && !isAuthRoute) {
        window.location.replace(
          getAuthRedirectPath(`${pathname}${search}${hash}`),
        )
      }
    }
  }
}

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        retry: (failureCount, error) => {
          if (error instanceof ApiError && error.status === 401) return false
          return failureCount < 3
        },
      },
    },
    queryCache: new QueryCache({ onError: handleApiError }),
    mutationCache: new MutationCache({ onError: handleApiError }),
  })
}

export default function QueryProvider({ children }: { children: ReactNode }) {
  const [queryClient] = useState(makeQueryClient)

  // The cache is not keyed by person, so when the stored token is removed or
  // replaced (here, in another tab, or by a 401) the previous person's data
  // must go. Signing in from anonymous needs nothing: every way out of a
  // session lands here, so an anonymous cache holds no one's personal data.
  // This effect runs after the children's, so queries gated on being signed
  // in are already disabled when the reset looks at them.
  const token = useAuthToken()
  const previousToken = useRef(token)
  useEffect(() => {
    const previous = previousToken.current
    previousToken.current = token
    if (previous !== null && previous !== token) {
      resetQueriesForNewIdentity(queryClient)
    }
  }, [token, queryClient])

  return (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
}
