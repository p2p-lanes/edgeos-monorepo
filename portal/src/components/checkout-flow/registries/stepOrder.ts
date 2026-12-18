import type { TicketingStepPublic } from "@/client"

/**
 * Enforce "Review & Confirm is always the last step of a flow".
 *
 * The backend guarantees this order, but stale caches and backoffice previews
 * can still carry an older one. Every confirm step moves to the end, after
 * every other step; both groups keep their relative order, so no other step
 * can follow any confirm step. The input is returned unchanged (same
 * reference) when it already follows the rule.
 */
export function normalizeConfirmStepOrder(
  steps: TicketingStepPublic[],
): TicketingStepPublic[] {
  const isConfirm = (step: TicketingStepPublic) => step.step_type === "confirm"
  const firstConfirm = steps.findIndex(isConfirm)
  if (firstConfirm < 0 || steps.slice(firstConfirm).every(isConfirm)) {
    return steps
  }
  return [
    ...steps.filter((step) => !isConfirm(step)),
    ...steps.filter(isConfirm),
  ]
}
