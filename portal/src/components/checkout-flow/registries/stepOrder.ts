import type { TicketingStepPublic } from "@/client"

/**
 * Enforce "Review & Confirm is always the last step of a flow".
 *
 * The backend guarantees this order, but stale caches and backoffice previews
 * can still carry an older one. The first confirm step moves to the end, after
 * every other step, which keep their relative order. The input is returned
 * unchanged (same reference) when confirm is already last or absent.
 */
export function normalizeConfirmStepOrder(
  steps: TicketingStepPublic[],
): TicketingStepPublic[] {
  const confirmIndex = steps.findIndex((step) => step.step_type === "confirm")
  if (confirmIndex < 0 || confirmIndex === steps.length - 1) return steps

  return [
    ...steps.slice(0, confirmIndex),
    ...steps.slice(confirmIndex + 1),
    steps[confirmIndex],
  ]
}
