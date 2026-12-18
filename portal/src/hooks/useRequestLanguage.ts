"use client"

import { useSyncExternalStore } from "react"
import {
  resolveRequestLanguage,
  subscribeRequestLanguage,
} from "@/lib/language-storage"

/**
 * The language API requests carry right now (see `resolveRequestLanguage`),
 * for the query keys of translated endpoints. Re-renders on a switch.
 */
export function useRequestLanguage(): string | null {
  return useSyncExternalStore(
    subscribeRequestLanguage,
    resolveRequestLanguage,
    () => null,
  )
}
