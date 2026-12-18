import { DndContext } from "@dnd-kit/core"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import type { TicketingStepPublic } from "@/client"
import { CONFIRM_PINNED_LABEL } from "./SortableStepCard"
import { StepCanvas } from "./StepCanvas"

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

function renderCanvas(steps: TicketingStepPublic[]) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <DndContext>
        <StepCanvas steps={steps} onEdit={() => {}} />
      </DndContext>
    </QueryClientProvider>,
  )
}

/** Drag handles carry dnd-kit's sortable role description. */
const dragHandles = (container: HTMLElement) =>
  container.querySelectorAll('[aria-roledescription="sortable"]')

describe("StepCanvas", () => {
  it("pins Review & Confirm: a lock instead of a drag handle", () => {
    const { container } = renderCanvas([
      step("Tickets", 0),
      step("FAQs", 1, { step_type: "faqs", template: "faqs" }),
      step("Review", 2, { step_type: "confirm", template: null }),
    ])

    // Only the two other steps can be dragged.
    expect(dragHandles(container)).toHaveLength(2)
    const lock = screen.getByRole("img", { name: CONFIRM_PINNED_LABEL })
    expect(lock).toBeVisible()
    // The lock sits on the confirm card.
    const review = screen.getByRole("button", { name: "Review" })
    expect(
      lock.compareDocumentPosition(review) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    expect(
      screen.getAllByRole("img", { name: CONFIRM_PINNED_LABEL }),
    ).toHaveLength(1)
  })

  it("shows no divider after confirm", () => {
    renderCanvas([
      step("Tickets", 0),
      step("Review", 1, { step_type: "confirm", template: null }),
    ])

    expect(screen.queryByText(/After Review & Confirm/)).toBeNull()
  })

  it("lets every step be dragged in a flow without a confirm step", () => {
    const { container } = renderCanvas([step("Tickets", 0), step("Merch", 1)])

    expect(dragHandles(container)).toHaveLength(2)
    expect(screen.queryByRole("img", { name: CONFIRM_PINNED_LABEL })).toBeNull()
  })
})
