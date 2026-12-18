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

import {
  ApiError,
  type TicketingStepPublic,
  TicketingStepsService,
} from "@/client"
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

function apiError(status: number, detail: string) {
  return new ApiError(
    { method: "POST", url: "/api/v1/ticketing-steps/reorder" },
    {
      url: "/api/v1/ticketing-steps/reorder",
      ok: false,
      status,
      statusText: "",
      body: { detail },
    },
    detail,
  )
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

  it("lands right before confirm, which stays last", async () => {
    const { onCreated } = renderPanel([
      step("tickets", 0),
      step("faqs", 1, { step_type: "faqs", template: "faqs" }),
      step("confirm", 2, { step_type: "confirm", template: null }),
    ])

    await createStep("Merch")

    await waitFor(() => expect(onCreated).toHaveBeenCalledWith("new"))
    // Sharing confirm's order sorts it before confirm on the server already.
    expect(mockCreate).toHaveBeenCalledWith({
      requestBody: expect.objectContaining({ order: 2, title: "Merch" }),
    })
    expect(mockReorder).toHaveBeenCalledWith({
      requestBody: {
        popup_id: "popup-1",
        sales_flow_id: "flow-1",
        step_ids: ["tickets", "faqs", "new", "confirm"],
      },
    })
    expect(TicketingStepsService.updateTicketingStep).not.toHaveBeenCalled()
  })

  it("stays quiet when compacting is refused because the list changed", async () => {
    mockReorder.mockRejectedValue(
      apiError(422, "step_ids must list every step"),
    )
    const { onCreated } = renderPanel(FLOW)

    await createStep("Merch")

    await waitFor(() => expect(onCreated).toHaveBeenCalledWith("new"))
    expect(toast.showErrorToast).not.toHaveBeenCalled()
  })

  it("reports other compaction failures, still as a created step", async () => {
    mockReorder.mockRejectedValue(apiError(403, "Not enough permissions"))
    const { onCreated } = renderPanel(FLOW)

    await createStep("Merch")

    await waitFor(() => expect(onCreated).toHaveBeenCalledWith("new"))
    expect(toast.showErrorToast).toHaveBeenCalledWith("Not enough permissions")
    expect(toast.showSuccessToast).toHaveBeenCalledWith("Step created")
  })

  it("does not compact when a drag starts saving during the create", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    })
    let finishCreate!: () => void
    mockCreate.mockReturnValue(
      new Promise((resolve) => {
        finishCreate = () => resolve(step("new", 1))
      }) as never,
    )
    const { onCreated } = renderPanel(FLOW, vi.fn(), queryClient)

    await createStep("Merch")
    await waitFor(() => expect(mockCreate).toHaveBeenCalledTimes(1))
    // A drag save starts while the create is in flight, and never settles.
    void queryClient
      .getMutationCache()
      .build(queryClient, {
        mutationKey: stepReorderMutationKey("flow-1"),
        mutationFn: () => new Promise(() => {}),
      })
      .execute(undefined)
    finishCreate()

    await waitFor(() => expect(onCreated).toHaveBeenCalledWith("new"))
    expect(mockCreate).toHaveBeenCalledWith({
      requestBody: expect.objectContaining({ order: 1 }),
    })
    expect(mockReorder).not.toHaveBeenCalled()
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

  it("goes last, without a reorder, in a flow with no confirm step", async () => {
    const { onCreated } = renderPanel([step("tickets", 0), step("merch", 4)])

    await createStep("Patron")

    await waitFor(() => expect(onCreated).toHaveBeenCalledWith("new"))
    expect(mockCreate).toHaveBeenCalledWith({
      requestBody: expect.objectContaining({ order: 5 }),
    })
    expect(mockReorder).not.toHaveBeenCalled()
  })
})
