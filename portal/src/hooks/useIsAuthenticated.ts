"use client"

import { useSyncExternalStore } from "react"
import { readAuthToken } from "@/lib/auth-session"

function subscribe(callback: () => void) {
  window.addEventListener("auth-change", callback)
  window.addEventListener("storage", callback)
  return () => {
    window.removeEventListener("auth-change", callback)
    window.removeEventListener("storage", callback)
  }
}

function getSnapshot() {
  return localStorage.getItem("token") !== null
}

function getServerSnapshot() {
  return false
}

export function useIsAuthenticated(): boolean {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot)
}

function getServerToken() {
  return null
}

/** The stored token, updated on `auth-change` here and on writes in other tabs. */
export function useAuthToken(): string | null {
  return useSyncExternalStore(subscribe, readAuthToken, getServerToken)
}

export function dispatchAuthChange() {
  window.dispatchEvent(new Event("auth-change"))
}
