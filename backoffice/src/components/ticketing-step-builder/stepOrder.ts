/**
 * Review & Confirm is always the last step of a flow.
 *
 * It is where the buyer pays, so every other step (any template, enabled or
 * not) comes before it. The backend enforces this
 * (backend/app/api/ticketing_step/ordering.py); these helpers mirror it so the
 * builder never sends an order that breaks it, and shows the same ordering
 * the backend and the portal use.
 */
import type { TicketingStepPublic } from "@/client"

export const CONFIRM_STEP_TYPE = "confirm"

type StepFields = Pick<
  TicketingStepPublic,
  "id" | "title" | "step_type" | "template" | "order"
>

export function isConfirmStep(step: Pick<StepFields, "step_type">): boolean {
  return step.step_type === CONFIRM_STEP_TYPE
}

/**
 * Steps in display order: by `order`, a confirm step after any other step
 * with the same `order`, then by id. Same tie-break as the backend's
 * `STEP_ORDER_BY`, so a freshly created step that shares confirm's `order`
 * shows before it, as it will in the checkout.
 */
export function sortSteps<T extends StepFields>(steps: readonly T[]): T[] {
  return [...steps].sort((a, b) => {
    const byOrder = (a.order ?? 0) - (b.order ?? 0)
    if (byOrder !== 0) return byOrder
    const byConfirm = Number(isConfirmStep(a)) - Number(isConfirmStep(b))
    if (byConfirm !== 0) return byConfirm
    return a.id < b.id ? -1 : a.id > b.id ? 1 : 0
  })
}

/**
 * The first step that sits after the first confirm step of an already
 * ordered list, or null when Review & Confirm is last. Only the first
 * confirm step is the anchor; a later confirm step is never reported.
 */
export function findStepAfterConfirm<T extends StepFields>(
  orderedSteps: readonly T[],
): T | null {
  const confirmIndex = orderedSteps.findIndex(isConfirmStep)
  if (confirmIndex === -1) return null
  return (
    orderedSteps.slice(confirmIndex + 1).find((s) => !isConfirmStep(s)) ?? null
  )
}

/** Same sentence the backend answers with, so both read alike. */
export function confirmLastViolationMessage(
  step: Pick<StepFields, "title">,
): string {
  return (
    "Review & Confirm must be the last step. " +
    `Move '${step.title}' before Review & Confirm.`
  )
}

export type StepMovePlan =
  | { kind: "noop" }
  | { kind: "invalid"; message: string }
  | { kind: "valid"; orderedIds: string[] }

/**
 * What dropping `activeId` onto `overId` would do to `orderedIds`.
 *
 * Review & Confirm stays pinned last: dragging it does nothing, and a step
 * dropped on it or past it lands right before it instead. `invalid` only
 * when the list already had another step after confirm (an order the
 * backend would refuse).
 */
export function planStepMove<T extends StepFields>(
  orderedIds: readonly string[],
  steps: readonly T[],
  activeId: string,
  overId: string,
): StepMovePlan {
  if (activeId === overId) return { kind: "noop" }
  const from = orderedIds.indexOf(activeId)
  const to = orderedIds.indexOf(overId)
  if (from === -1 || to === -1) return { kind: "noop" }

  const byId = new Map(steps.map((step) => [step.id, step]))
  const isConfirmId = (id: string) => {
    const step = byId.get(id)
    return !!step && isConfirmStep(step)
  }
  if (isConfirmId(activeId)) return { kind: "noop" }

  const next = [...orderedIds]
  next.splice(to, 0, ...next.splice(from, 1))
  // Clamp: never past the first Review & Confirm.
  const confirmIndex = next.findIndex(isConfirmId)
  const landed = next.indexOf(activeId)
  if (confirmIndex !== -1 && landed > confirmIndex) {
    next.splice(landed, 1)
    next.splice(confirmIndex, 0, activeId)
  }
  if (next.every((id, i) => id === orderedIds[i])) return { kind: "noop" }

  const resulting = next
    .map((id) => byId.get(id))
    .filter((step): step is T => !!step)
  const offender = findStepAfterConfirm(resulting)
  if (offender) {
    return { kind: "invalid", message: confirmLastViolationMessage(offender) }
  }
  return { kind: "valid", orderedIds: next }
}

/**
 * `orderedIds` with `newId` placed right before the first confirm step, or
 * at the end when the flow has none.
 */
export function insertBeforeConfirm<T extends StepFields>(
  orderedSteps: readonly T[],
  newId: string,
): string[] {
  const ids = orderedSteps.map((step) => step.id).filter((id) => id !== newId)
  const confirmIndex = orderedSteps
    .filter((step) => step.id !== newId)
    .findIndex(isConfirmStep)
  if (confirmIndex === -1) return [...ids, newId]
  ids.splice(confirmIndex, 0, newId)
  return ids
}
