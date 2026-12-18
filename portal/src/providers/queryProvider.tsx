"use client"

import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query"
import { type ReactNode, useEffect, useState } from "react"
import { ApiError } from "@/client"
import { staleTimes } from "@/lib/query-stale-times"
import { getAuthRedirectPath } from "@/lib/safe-return-to"
import { discardSessionToken, syncSessionFromStorage } from "@/lib/session"

function handleApiError(error: Error) {
  if (error instanceof ApiError && error.status === 401) {
    if (typeof window !== "undefined") {
      discardSessionToken()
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
        // Per-resource values live in the query options (see staleTimes).
        staleTime: staleTimes.default,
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

  // Another tab signed in or out: never keep showing the previous person.
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key === null || event.key === "token") {
        syncSessionFromStorage(queryClient)
      }
    }
    window.addEventListener("storage", onStorage)
    return () => window.removeEventListener("storage", onStorage)
  }, [queryClient])

  return (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
}
