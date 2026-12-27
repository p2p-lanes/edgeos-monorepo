import type { ThemeConfig } from "@edgeos/shared-theme"
import { useCallback, useEffect, useState } from "react"
import { isThemeEqual } from "./themeHelpers"

export const MAX_THEME_HISTORY = 50
export const HISTORY_COALESCE_WINDOW_MS = 500

export interface ThemeHistorySetOptions {
  /**
   * Coalesces consecutive edits sharing the same `mergeKey` within
   * `HISTORY_COALESCE_WINDOW_MS` by replacing `present` without pushing
   * another undo entry (e.g. while dragging a color picker, slider, or typing CSS).
   */
  mergeKey?: string
}

interface HistoryState {
  past: ThemeConfig[]
  present: ThemeConfig
  future: ThemeConfig[]
  lastMergeKey: string | null
  lastMergeAt: number
}

export interface ThemeHistoryApi {
  present: ThemeConfig
  canUndo: boolean
  canRedo: boolean
  historyLength: number
  set: (
    updater: ThemeConfig | ((prev: ThemeConfig) => ThemeConfig),
    options?: ThemeHistorySetOptions,
  ) => void
  undo: () => void
  redo: () => void
  reset: (next: ThemeConfig) => void
}

/**
 * Client-side undo/redo history stack for ThemeConfig edits, capped at 50 steps.
 */
export function useThemeHistory(
  initial: ThemeConfig = {},
  maxEntries = MAX_THEME_HISTORY,
): ThemeHistoryApi {
  const [state, setState] = useState<HistoryState>(() => ({
    past: [],
    present: initial,
    future: [],
    lastMergeKey: null,
    lastMergeAt: 0,
  }))

  const set = useCallback(
    (
      updater: ThemeConfig | ((prev: ThemeConfig) => ThemeConfig),
      options?: ThemeHistorySetOptions,
    ) => {
      const now = Date.now()
      const mergeKey = options?.mergeKey ?? null
      setState((prev) => {
        const next =
          typeof updater === "function" ? updater(prev.present) : updater
        if (isThemeEqual(prev.present, next)) {
          return prev
        }

        const shouldCoalesce =
          mergeKey !== null &&
          prev.lastMergeKey === mergeKey &&
          prev.past.length > 0 &&
          now - prev.lastMergeAt <= HISTORY_COALESCE_WINDOW_MS

        if (shouldCoalesce) {
          return {
            past: prev.past,
            present: next,
            future: [],
            lastMergeKey: mergeKey,
            lastMergeAt: now,
          }
        }

        const nextPast = [...prev.past, prev.present]
        if (nextPast.length > maxEntries) {
          nextPast.splice(0, nextPast.length - maxEntries)
        }
        return {
          past: nextPast,
          present: next,
          future: [],
          lastMergeKey: mergeKey,
          lastMergeAt: now,
        }
      })
    },
    [maxEntries],
  )

  const undo = useCallback(() => {
    setState((prev) => {
      if (prev.past.length === 0) return prev
      const previous = prev.past[prev.past.length - 1]
      return {
        past: prev.past.slice(0, -1),
        present: previous,
        future: [prev.present, ...prev.future].slice(0, maxEntries),
        lastMergeKey: null,
        lastMergeAt: 0,
      }
    })
  }, [maxEntries])

  const redo = useCallback(() => {
    setState((prev) => {
      if (prev.future.length === 0) return prev
      const next = prev.future[0]
      return {
        past: [...prev.past, prev.present].slice(-maxEntries),
        present: next,
        future: prev.future.slice(1),
        lastMergeKey: null,
        lastMergeAt: 0,
      }
    })
  }, [maxEntries])

  const reset = useCallback((next: ThemeConfig) => {
    setState({
      past: [],
      present: next,
      future: [],
      lastMergeKey: null,
      lastMergeAt: 0,
    })
  }, [])

  return {
    present: state.present,
    canUndo: state.past.length > 0,
    canRedo: state.future.length > 0,
    historyLength: state.past.length,
    set,
    undo,
    redo,
    reset,
  }
}

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  const tag = target.tagName
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true
  return target.isContentEditable
}

/**
 * Binds Cmd/Ctrl+Z (undo) and Cmd/Ctrl+Shift+Z / Ctrl+Y (redo) while
 * leaving native text-input undo untouched when editing text fields.
 */
export function useThemeHistoryShortcuts(
  undo: () => void,
  redo: () => void,
  enabled = true,
) {
  useEffect(() => {
    if (!enabled) return
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.altKey) return
      if (isEditableElement(event.target)) return
      const key = event.key.toLowerCase()
      if (key === "z" && !event.shiftKey) {
        event.preventDefault()
        undo()
      } else if (
        (key === "z" && event.shiftKey) ||
        (key === "y" && !event.metaKey)
      ) {
        event.preventDefault()
        redo()
      }
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [undo, redo, enabled])
}
