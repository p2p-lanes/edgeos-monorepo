"use client"

import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query"
import { type ReactNode, useEffect, useState } from "react"
import { ApiError } from "@/client"
import {
  authRedirectFromHere,
  clearAuthToken,
  handleTokenChangedInAnotherTab,
  isCurrentSessionUnauthorized,
  isPrivateRoute,
} from "@/lib/auth-session"

function handleApiError(error: Error) {
  if (typeof window === "undefined") return
  // A 401 for a request sent with an older token, or with none, is not about
  // whoever is signed in now. An anonymous request never matches, so the
  // reload below cannot loop.
  if (!isCurrentSessionUnauthorized(error)) return
  clearAuthToken("none")
  // A full page load either way, so nothing cached for the signed-out person
  // stays in memory.
  if (isPrivateRoute(window.location.pathname)) {
    window.location.replace(authRedirectFromHere())
  } else {
    window.location.reload()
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

  // The token is shared by every tab but each tab has its own cache.
  useEffect(() => {
    window.addEventListener("storage", handleTokenChangedInAnotherTab)
    return () =>
      window.removeEventListener("storage", handleTokenChangedInAnotherTab)
  }, [])

  return (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
}
