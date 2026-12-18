"use client"

import { useSyncExternalStore } from "react"
import { AUTH_CHANGE_EVENT, readSessionToken } from "@/lib/auth-session"

function subscribe(callback: () => void) {
  window.addEventListener(AUTH_CHANGE_EVENT, callback)
  window.addEventListener("storage", callback)
  return () => {
    window.removeEventListener(AUTH_CHANGE_EVENT, callback)
    window.removeEventListener("storage", callback)
  }
}

function getSnapshot() {
  return readSessionToken() !== null
}

function getServerSnapshot() {
  return false
}

export function useIsAuthenticated(): boolean {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot)
}
