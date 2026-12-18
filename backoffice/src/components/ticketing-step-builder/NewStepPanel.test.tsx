/**
 * Where a new step lands: right before Review & Confirm, which is always
 * the last step.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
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
    ProductsService: { listProductCategories: vi.fn().mockResolvedValue([]) },
    TicketingStepsService: {
      createTicketingStep: vi.fn(),
      reorderTicketingSteps: vi.fn(),
      updateTicketingStep: vi.fn(),
    },
  }
})

import { type TicketingStepPublic, TicketingStepsService } from "@/client"
import { NewStepPanel } from "./NewStepPanel"
import { stepReorderMutationKey } from "./useStepReorder"

const mockCreate = vi.mocked(TicketingStepsService.createTicketingStep)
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

const FLOW = [
  step("tickets", 0),
  step("confirm", 1, { step_type: "confirm", template: null }),
]

function renderPanel(
  steps: TicketingStepPublic[],
  onCreated = vi.fn(),
  queryClient = new QueryClient({
    defaultOptions: { mutations: { retry: false } },
  }),
) {
  render(
    <QueryClientProvider client={queryClient}>
      <NewStepPanel
        popupId="popup-1"
        salesFlowId="flow-1"
        steps={steps}
        onCreated={onCreated}
        onCancel={vi.fn()}
      />
    </QueryClientProvider>,
  )
  return { onCreated }
}

async function createStep(title: string) {
  const user = userEvent.setup()
  await user.type(screen.getByLabelText("Title"), title)
  await user.click(screen.getByRole("button", { name: "Create Step" }))
}

describe("NewStepPanel placement", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockCreate.mockResolvedValue(step("new", 3))
    mockReorder.mockResolvedValue({
      results: [],
      paging: { offset: 0, limit: 0, total: 0 },
    } as never)
  })

  it("appends the step and leaves placing it before confirm to the server", async () => {
    const { onCreated } = renderPanel([
      step("tickets", 0),
      step("faqs", 1, { step_type: "faqs", template: "faqs" }),
      step("confirm", 2, { step_type: "confirm", template: null }),
    ])

    await createStep("Merch")

    await waitFor(() => expect(onCreated).toHaveBeenCalledWith("new"))
    expect(mockCreate).toHaveBeenCalledWith({
      requestBody: expect.objectContaining({ order: 3, title: "Merch" }),
    })
    // No follow-up write: resending the whole order could undo a reorder
    // another organizer saved meanwhile.
    expect(mockReorder).not.toHaveBeenCalled()
    expect(TicketingStepsService.updateTicketingStep).not.toHaveBeenCalled()
  })

  it("keeps Create disabled while a drag is still saving", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    })
    let settle!: () => void
    void queryClient
      .getMutationCache()
      .build(queryClient, {
        mutationKey: stepReorderMutationKey("flow-1"),
        mutationFn: () =>
          new Promise<void>((resolve) => {
            settle = resolve
          }),
      })
      .execute(undefined)
    renderPanel(FLOW, vi.fn(), queryClient)
    const user = userEvent.setup()
    await user.type(screen.getByLabelText("Title"), "Merch")

    const create = screen.getByRole("button", { name: "Create Step" })
    expect(create).toBeDisabled()
    await user.click(create)
    expect(mockCreate).not.toHaveBeenCalled()

    settle()
    await waitFor(() => expect(create).toBeEnabled())
  })

  it("does not wait for a drag saving in another flow", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    })
    void queryClient
      .getMutationCache()
      .build(queryClient, {
        mutationKey: stepReorderMutationKey("flow-2"),
        mutationFn: () => new Promise(() => {}),
      })
      .execute(undefined)
    renderPanel(FLOW, vi.fn(), queryClient)
    const user = userEvent.setup()
    await user.type(screen.getByLabelText("Title"), "Merch")

    expect(screen.getByRole("button", { name: "Create Step" })).toBeEnabled()
  })

  it("goes last in a flow with no confirm step", async () => {
    const { onCreated } = renderPanel([step("tickets", 0), step("merch", 4)])

    await createStep("Patron")

    await waitFor(() => expect(onCreated).toHaveBeenCalledWith("new"))
    expect(mockCreate).toHaveBeenCalledWith({
      requestBody: expect.objectContaining({ order: 5 }),
    })
    expect(mockReorder).not.toHaveBeenCalled()
  })
})
