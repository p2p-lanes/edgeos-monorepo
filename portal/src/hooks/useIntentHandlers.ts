"use client"

import { type PointerEvent, useRef } from "react"

/**
 * Pointer, focus and touch handlers that call `onIntent` once when the
 * person is about to activate an element. It fires again only after the
 * pointer has left or focus has moved away, so one hover asks once instead of
 * on every event.
 *
 * A tap emits pointerenter, touchstart, pointerleave, touchend, focus and
 * click in that order. Its pointerleave does not re-arm, or the focus right
 * after it would ask a second time: after a touch, only blur re-arms.
 */
export function useIntentHandlers(onIntent: (() => void) | undefined) {
  const armed = useRef(true)
  const touched = useRef(false)
  if (!onIntent) return {}
  const fire = () => {
    if (!armed.current) return
    armed.current = false
    onIntent()
  }
  return {
    onPointerEnter: fire,
    onFocus: fire,
    onTouchStart: () => {
      touched.current = true
      fire()
    },
    onPointerLeave: (event: PointerEvent) => {
      if (event.pointerType === "touch" || touched.current) return
      armed.current = true
    },
    onBlur: () => {
      touched.current = false
      armed.current = true
    },
  }
}
