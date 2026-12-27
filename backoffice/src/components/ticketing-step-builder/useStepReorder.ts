import type { DragEndEvent } from "@dnd-kit/core"
import {
  useIsMutating,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query"
import { useEffect, useMemo, useRef, useState } from "react"

import {
  type ApiError,
  type TicketingStepPublic,
  TicketingStepsService,
} from "@/client"
import useCustomToast from "@/hooks/useCustomToast"
import { createErrorHandler } from "@/utils"
import { planStepMove } from "./stepOrder"

interface UseStepReorderArgs {
  popupId: string
  salesFlowId: string | undefined
  /** The flow's steps, already in display order (see `sortSteps`). */
  steps: TicketingStepPublic[]
}

/** Shared by every reorder of a flow, so they run one at a time. */
export function stepReorderMutationKey(salesFlowId: string | undefined) {
  return ["step-reorder", salesFlowId ?? ""] as const
}

/**
 * Drag-and-drop reordering of one flow's steps.
 *
 * Review & Confirm stays last (see `planStepMove`): dragging it does
 * nothing, and a step dropped on or past it lands right before it. A move
 * that would still leave a step after it (only possible on a list that
 * already broke the rule) is not sent, and the list stays as it was. A
 * valid move shows at once and is saved in one request, which the backend
 * validates as a whole.
 *
 * Quick consecutive drops are saved one after the other (same mutation
 * scope), so the server ends on the last one. While any save is pending
 * the list keeps showing the latest move: refetches don't reset it, and the
 * step list is only refetched once the last save settles. If a save is
 * refused, the list then goes back to the last order the server accepted.
 */
export function useStepReorder({
  popupId,
  salesFlowId,
  steps,
}: UseStepReorderArgs) {
  const queryClient = useQueryClient()
  const { showErrorToast, showWarningToast } = useCustomToast()
  const mutationKey = stepReorderMutationKey(salesFlowId)

  const savedOrder = useMemo(() => steps.map((step) => step.id), [steps])
  const [displayOrder, setDisplayOrder] = useState<string[]>(savedOrder)
  // Saves sent and not yet settled, and the last order the server accepted.
  const pendingSaves = useRef(0)
  const confirmedOrder = useRef<string[]>(savedOrder)
  // The steps the server returned for the last accepted save, if any.
  const confirmedSteps = useRef<TicketingStepPublic[] | null>(null)

  useEffect(() => {
    // A refetch that lands mid-save carries an order the pending saves are
    // about to replace; showing it would make the list jump back and forth.
    if (pendingSaves.current > 0) return
    confirmedOrder.current = savedOrder
    setDisplayOrder(savedOrder)
  }, [savedOrder])

  const orderedSteps = useMemo(() => {
    const byId = new Map(steps.map((step) => [step.id, step]))
    const ordered = displayOrder
      .map((id) => byId.get(id))
      .filter((step): step is TicketingStepPublic => !!step)
    // Until the effect above catches up with a new step list, show it as is.
    return ordered.length === steps.length ? ordered : steps
  }, [steps, displayOrder])

  const reorderMutation = useMutation({
    mutationKey,
    scope: { id: `step-reorder-${salesFlowId ?? ""}` },
    mutationFn: (stepIds: string[]) =>
      TicketingStepsService.reorderTicketingSteps({
        requestBody: {
          popup_id: popupId,
          sales_flow_id: salesFlowId!,
          step_ids: stepIds,
        },
      }),
    onSuccess: (data, stepIds) => {
      confirmedOrder.current = data.results.length
        ? data.results.map((step) => step.id)
        : stepIds
      confirmedSteps.current = data.results.length ? data.results : null
    },
    onError: (err: ApiError) => {
      createErrorHandler(showErrorToast)(err)
    },
    onSettled: () => {
      pendingSaves.current -= 1
      if (pendingSaves.current > 0) return
      // The last save is done: show what the server holds, then resync.
      setDisplayOrder(confirmedOrder.current)
      // Put the saved steps in the cache right away: until the refetch
      // lands, anything reading `order` from them (the new-step panel)
      // would otherwise see the order from before the drag.
      const saved = confirmedSteps.current
      confirmedSteps.current = null
      if (saved) {
        queryClient.setQueryData<{ results: TicketingStepPublic[] }>(
          ["ticketing-steps", popupId, salesFlowId],
          (old) => (old ? { ...old, results: saved } : old),
        )
      }
      queryClient.invalidateQueries({ queryKey: ["ticketing-steps"] })
    },
  })

  const isSaving = useIsMutating({ mutationKey }) > 0

  const handleDragEnd = (event: DragEndEvent) => {
    const { active, over } = event
    if (!over || !salesFlowId) return

    const plan = planStepMove(
      orderedSteps.map((step) => step.id),
      steps,
      String(active.id),
      String(over.id),
    )
    if (plan.kind === "noop") return
    if (plan.kind === "invalid") {
      showWarningToast("Step not moved", plan.message)
      return
    }
    setDisplayOrder(plan.orderedIds)
    pendingSaves.current += 1
    reorderMutation.mutate(plan.orderedIds)
  }

  return { orderedSteps, handleDragEnd, isSaving }
}
