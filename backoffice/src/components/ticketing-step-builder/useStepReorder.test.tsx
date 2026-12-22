import type { DragEndEvent } from "@dnd-kit/core"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, renderHook, waitFor } from "@testing-library/react"
import type { ReactNode } from "react"
import { beforeEach, describe, expect, it, vi } from "vitest"

const toast = vi.hoisted(() => ({
  showSuccessToast: vi.fn(),
  showErrorToast: vi.fn(),
  showWarningToast: vi.fn(),
}))

vi.mock("@/hooks/useCustomToast", () => ({ default: () => toast }))

vi.mock("@/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/client")>()
  return {
    ...actual,
    TicketingStepsService: { reorderTicketingSteps: vi.fn() },
  }
})

import {
  ApiError,
  type TicketingStepPublic,
  TicketingStepsService,
} from "@/client"
import { confirmLastViolationMessage } from "./stepOrder"
import { useStepReorder } from "./useStepReorder"

const mockReorder = vi.mocked(TicketingStepsService.reorderTicketingSteps)

function step(
  id: string,
  order: number,
  overrides: Partial<TicketingStepPublic> = {},
): TicketingStepPublic {
  return {
    id,
    tenant_id: "tenant-1",
    popup_id: "popup-1",
    sales_flow_id: "flow-1",
    step_type: "tickets",
    title: id,
    order,
    is_enabled: true,
    protected: false,
    template: "ticket-select",
    ...overrides,
  }
}

const STEPS = [
  step("tickets", 0, { title: "Tickets" }),
  step("faqs", 1, { step_type: "faqs", template: "faqs" }),
  step("confirm", 2, { step_type: "confirm", template: null }),
]

function drop(activeId: string, overId: string): DragEndEvent {
  return {
    active: { id: activeId },
    over: { id: overId },
  } as unknown as DragEndEvent
}

function renderReorder(steps: TicketingStepPublic[] = STEPS) {
  const queryClient = new QueryClient({
    defaultOptions: { mutations: { retry: false } },
  })
  const invalidate = vi.spyOn(queryClient, "invalidateQueries")
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
  const hook = renderHook(
    () =>
      useStepReorder({
        popupId: "popup-1",
        salesFlowId: "flow-1",
        steps,
      }),
    { wrapper },
  )
  return { ...hook, invalidate, queryClient }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

const EMPTY_LIST = {
  results: [],
  paging: { offset: 0, limit: 0, total: 0 },
} as never

function refused(detail: string) {
  return new ApiError(
    { method: "POST", url: "/api/v1/ticketing-steps/reorder" },
    {
      url: "/api/v1/ticketing-steps/reorder",
      ok: false,
      status: 422,
      statusText: "Unprocessable Entity",
      body: { detail },
    },
    "Unprocessable Entity",
  )
}

// Three steps before confirm, which is last.
const FOUR_STEPS = [
  step("tickets", 0),
  step("merch", 1, { template: "merch-image" }),
  step("faqs", 2, { step_type: "faqs", template: "faqs" }),
  step("confirm", 3, { step_type: "confirm", template: null }),
]
// Drag 1: merch onto tickets. Drag 2, from there: faqs onto merch.
const ORDER_A = ["merch", "tickets", "faqs", "confirm"]
const ORDER_B = ["faqs", "merch", "tickets", "confirm"]

const ids = (steps: TicketingStepPublic[]) => steps.map((s) => s.id)

describe("useStepReorder", () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it("places a step dropped on confirm right before it", async () => {
    mockReorder.mockResolvedValue(EMPTY_LIST)
    const { result } = renderReorder()

    act(() => result.current.handleDragEnd(drop("tickets", "confirm")))

    expect(ids(result.current.orderedSteps)).toEqual([
      "faqs",
      "tickets",
      "confirm",
    ])
    await waitFor(() => expect(mockReorder).toHaveBeenCalledTimes(1))
    expect(mockReorder.mock.calls[0][0].requestBody.step_ids).toEqual([
      "faqs",
      "tickets",
      "confirm",
    ])
    expect(toast.showWarningToast).not.toHaveBeenCalled()
  })

  it("ignores a drag of Review & Confirm", () => {
    const { result } = renderReorder()

    act(() => result.current.handleDragEnd(drop("confirm", "tickets")))

    expect(mockReorder).not.toHaveBeenCalled()
    expect(toast.showWarningToast).not.toHaveBeenCalled()
    expect(ids(result.current.orderedSteps)).toEqual(ids(STEPS))
  })

  it("refuses, without calling the API, a move that leaves a step after confirm", () => {
    // A list saved before the rule, with a step still after confirm.
    const legacy = [
      step("tickets", 0),
      step("merch", 1, { template: "merch-image" }),
      step("confirm", 2, { step_type: "confirm", template: null }),
      step("faqs", 3, { step_type: "faqs", template: "faqs", title: "FAQs" }),
    ]
    const { result } = renderReorder(legacy)

    act(() => result.current.handleDragEnd(drop("merch", "tickets")))

    expect(mockReorder).not.toHaveBeenCalled()
    expect(toast.showWarningToast).toHaveBeenCalledWith(
      "Step not moved",
      confirmLastViolationMessage({ title: "FAQs" }),
    )
    expect(ids(result.current.orderedSteps)).toEqual(ids(legacy))
  })

  it("saves a valid move in one reorder call with every step", async () => {
    mockReorder.mockResolvedValue({
      results: [],
      paging: { offset: 0, limit: 0, total: 0 },
    } as never)
    const { result } = renderReorder()

    act(() => result.current.handleDragEnd(drop("faqs", "tickets")))

    expect(ids(result.current.orderedSteps)).toEqual([
      "faqs",
      "tickets",
      "confirm",
    ])
    await waitFor(() => expect(mockReorder).toHaveBeenCalledTimes(1))
    expect(mockReorder).toHaveBeenCalledWith({
      requestBody: {
        popup_id: "popup-1",
        sales_flow_id: "flow-1",
        step_ids: ["faqs", "tickets", "confirm"],
      },
    })
  })

  it("snaps back and shows the server's reason when the save is refused", async () => {
    const detail =
      "Review & Confirm must be the last step. Move 'Tickets' before Review & Confirm."
    mockReorder.mockRejectedValue(
      new ApiError(
        { method: "POST", url: "/api/v1/ticketing-steps/reorder" },
        {
          url: "/api/v1/ticketing-steps/reorder",
          ok: false,
          status: 422,
          statusText: "Unprocessable Entity",
          body: { detail },
        },
        "Unprocessable Entity",
      ),
    )
    const { result } = renderReorder()

    act(() => result.current.handleDragEnd(drop("faqs", "tickets")))

    await waitFor(() =>
      expect(toast.showErrorToast).toHaveBeenCalledWith(detail),
    )
    expect(ids(result.current.orderedSteps)).toEqual(ids(STEPS))
  })

  describe("the step list cache", () => {
    const CACHE_KEY = ["ticketing-steps", "popup-1", "flow-1"]
    const PAGING = { offset: 0, limit: 100, total: 3 }

    it("holds the server's steps as soon as the save succeeds", async () => {
      const saved = [
        step("faqs", 0, { step_type: "faqs", template: "faqs" }),
        step("tickets", 1, { title: "Tickets" }),
        step("confirm", 2, { step_type: "confirm", template: null }),
      ]
      mockReorder.mockResolvedValue({ results: saved, paging: PAGING } as never)
      const { result, queryClient } = renderReorder()
      queryClient.setQueryData(CACHE_KEY, { results: STEPS, paging: PAGING })

      act(() => result.current.handleDragEnd(drop("faqs", "tickets")))

      await waitFor(() => expect(result.current.isSaving).toBe(false))
      // The new orders, not the ones from before the drag, while the
      // refetch is pending; the rest of the response is kept.
      expect(queryClient.getQueryData(CACHE_KEY)).toEqual({
        results: saved,
        paging: PAGING,
      })
    })

    it("is left alone when the save is refused", async () => {
      mockReorder.mockRejectedValue(refused("refused"))
      const { result, queryClient } = renderReorder()
      queryClient.setQueryData(CACHE_KEY, { results: STEPS, paging: PAGING })

      act(() => result.current.handleDragEnd(drop("faqs", "tickets")))

      await waitFor(() =>
        expect(toast.showErrorToast).toHaveBeenCalledWith("refused"),
      )
      await waitFor(() => expect(result.current.isSaving).toBe(false))
      expect(queryClient.getQueryData(CACHE_KEY)).toEqual({
        results: STEPS,
        paging: PAGING,
      })
    })
  })

  describe("two quick consecutive drags", () => {
    it("saves them one after the other and ends on the second", async () => {
      const first = deferred<never>()
      mockReorder
        .mockReturnValueOnce(first.promise as never)
        .mockResolvedValueOnce(EMPTY_LIST)
      const { result, invalidate } = renderReorder(FOUR_STEPS)

      act(() => result.current.handleDragEnd(drop("merch", "tickets")))
      act(() => result.current.handleDragEnd(drop("faqs", "merch")))

      expect(ids(result.current.orderedSteps)).toEqual(ORDER_B)
      await waitFor(() => expect(mockReorder).toHaveBeenCalledTimes(1))
      // The second waits for the first instead of racing it.
      await new Promise((r) => setTimeout(r, 20))
      expect(mockReorder).toHaveBeenCalledTimes(1)
      expect(result.current.isSaving).toBe(true)

      await act(async () => first.resolve(EMPTY_LIST))

      await waitFor(() => expect(mockReorder).toHaveBeenCalledTimes(2))
      expect(
        mockReorder.mock.calls.map(([c]) => c.requestBody.step_ids),
      ).toEqual([ORDER_A, ORDER_B])
      await waitFor(() => expect(result.current.isSaving).toBe(false))
      expect(ids(result.current.orderedSteps)).toEqual(ORDER_B)
      // One resync, after the last save, not one per save.
      expect(invalidate).toHaveBeenCalledTimes(1)
    })

    it("keeps the second move when only the first is refused", async () => {
      mockReorder
        .mockRejectedValueOnce(refused("first refused"))
        .mockResolvedValueOnce(EMPTY_LIST)
      const { result } = renderReorder(FOUR_STEPS)

      act(() => result.current.handleDragEnd(drop("merch", "tickets")))
      act(() => result.current.handleDragEnd(drop("faqs", "merch")))

      await waitFor(() => expect(mockReorder).toHaveBeenCalledTimes(2))
      await waitFor(() => expect(result.current.isSaving).toBe(false))
      expect(toast.showErrorToast).toHaveBeenCalledWith("first refused")
      expect(ids(result.current.orderedSteps)).toEqual(ORDER_B)
    })

    it("goes back to the last accepted order when the second is refused", async () => {
      mockReorder
        .mockResolvedValueOnce(EMPTY_LIST)
        .mockRejectedValueOnce(refused("second refused"))
      const { result } = renderReorder(FOUR_STEPS)

      act(() => result.current.handleDragEnd(drop("merch", "tickets")))
      act(() => result.current.handleDragEnd(drop("faqs", "merch")))

      await waitFor(() =>
        expect(toast.showErrorToast).toHaveBeenCalledWith("second refused"),
      )
      await waitFor(() => expect(result.current.isSaving).toBe(false))
      expect(ids(result.current.orderedSteps)).toEqual(ORDER_A)
    })
  })
})
