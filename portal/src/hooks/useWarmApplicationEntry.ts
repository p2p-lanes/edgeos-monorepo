"use client"

import { useQueryClient } from "@tanstack/react-query"
import { useRouter } from "next/navigation"
import { useCallback } from "react"
import { prefetchApplicationEntry } from "@/hooks/applicationEntryPrefetch"

/**
 * Returns a callback for the moment someone is about to open a gathering's
 * application (hover, focus or touch of its button): it prefetches the route
 * and the data the page reads, except the entry gate, which the page always
 * checks itself.
 */
export function useWarmApplicationEntry() {
  const queryClient = useQueryClient()
  const router = useRouter()
  return useCallback(
    (popup: { id: string; slug: string }) => {
      router.prefetch(`/portal/${popup.slug}/application`)
      void prefetchApplicationEntry(queryClient, popup.id)
    },
    [queryClient, router],
  )
}
