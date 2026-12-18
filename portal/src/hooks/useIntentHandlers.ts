"use client"

import { useRef } from "react"

/**
 * Pointer, focus and touch handlers that call `onIntent` once when the
 * person is about to activate an element. It fires again only after the
 * pointer has left or focus has moved away, so one hover (or a touch, which
 * also emits pointer events) asks once instead of on every event.
 */
export function useIntentHandlers(onIntent: (() => void) | undefined) {
  const armed = useRef(true)
  if (!onIntent) return {}
  const fire = () => {
    if (!armed.current) return
    armed.current = false
    onIntent()
  }
  const rearm = () => {
    armed.current = true
  }
  return {
    onPointerEnter: fire,
    onFocus: fire,
    onTouchStart: fire,
    onPointerLeave: rearm,
    onBlur: rearm,
  }
}
