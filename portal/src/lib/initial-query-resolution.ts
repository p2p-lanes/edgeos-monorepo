"use client"

import { useRef } from "react"

interface InitialQueryResolutionState {
  isPending: boolean
  isFetching: boolean
  isFetchedAfterMount: boolean
}

export function useInitialQueryResolution(
  key: string,
  state: InitialQueryResolutionState,
): boolean {
  const pending = isInitialQueryResolutionPending(state)
  const resolution = useRef({ key, isSettled: !pending })

  if (resolution.current.key !== key) {
    resolution.current = { key, isSettled: !pending }
  } else if (!pending) {
    resolution.current.isSettled = true
  }

  return !resolution.current.isSettled
}

export function isInitialQueryResolutionPending({
  isPending,
  isFetching,
  isFetchedAfterMount,
}: InitialQueryResolutionState): boolean {
  return isPending || (isFetching && !isFetchedAfterMount)
}

interface FreshQueryState {
  status: "pending" | "error" | "success"
  fetchStatus: "fetching" | "paused" | "idle"
  isFetchedAfterMount: boolean
}

/**
 * Where a query stands for a check that must be answered anew each time a
 * screen opens (the application entry gate):
 * - `pending`: no answer from this opening yet (show a loader, never the
 *   cached answer).
 * - `ready`: a request made for this opening succeeded. Kept for the rest of
 *   the opening, so a later background refetch failing does not take the
 *   screen away.
 * - `failed`: the request for this opening failed (cached data is ignored).
 * - `offline`: the request is paused until the network comes back.
 */
export type FreshQueryResolution = "pending" | "ready" | "failed" | "offline"

export function useFreshQueryResolution(
  key: string,
  state: FreshQueryState,
): FreshQueryResolution {
  const current = freshQueryResolution(state)
  const ready = useRef({ key, value: current === "ready" })

  if (ready.current.key !== key) {
    ready.current = { key, value: current === "ready" }
  } else if (current === "ready") {
    ready.current.value = true
  }

  return ready.current.value ? "ready" : current
}

export function freshQueryResolution({
  status,
  fetchStatus,
  isFetchedAfterMount,
}: FreshQueryState): FreshQueryResolution {
  if (fetchStatus === "paused") return "offline"
  if (fetchStatus === "fetching" || !isFetchedAfterMount) return "pending"
  return status === "success" ? "ready" : "failed"
}
