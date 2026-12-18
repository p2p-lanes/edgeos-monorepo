import { renderHook, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError, FormFieldsService, SalesFlowsService } from "@/client"
import { CancelablePromise } from "@/client/core/CancelablePromise"
import { queryKeys } from "@/lib/query-keys"
import {
  createQueryWrapper,
  createTestQueryClient,
  TestQueryProvider,
} from "@/test/query"
import { useApplicationEntryFlow } from "./useApplicationEntryFlow"

vi.mock("@/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/client")>()),
  SalesFlowsService: {
    resolvePortalApplicationFlow: vi.fn(),
    listPortalSalesFlows: vi.fn(),
  },
  FormFieldsService: { getPortalApplicationSchema: vi.fn() },
}))

const invited = {
  id: "invited-id",
  slug: "invited",
  name: "By personal invitation",
  order: 0,
  type: "application" as const,
  requires_application_fee: false,
  application_fee_amount: null,
  application_layout: "single_page" as const,
}

function apiError(status: number) {
  return new ApiError(
    { method: "GET", url: "/sales-flows/portal/application" },
    { url: "", ok: false, status, statusText: "Unavailable", body: {} },
    "Unavailable",
  )
}

const FLOW_ID = "0b6a3c1e-2f4d-4a5b-8c9d-0e1f2a3b4c5d"

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(FormFieldsService.getPortalApplicationSchema).mockResolvedValue({})
})

const pending = () =>
  new CancelablePromise<
    Awaited<ReturnType<typeof SalesFlowsService.resolvePortalApplicationFlow>>
  >(() => {})

it.each([
  "invited",
  "invited-id",
])("resolves the explicit entry %s without fetching or populating discovery", async (identifier) => {
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockResolvedValue(
    invited,
  )
  const { result } = renderHook(
    () => useApplicationEntryFlow("popup-id", identifier),
    { wrapper: TestQueryProvider },
  )

  await waitFor(() => expect(result.current.data).toEqual(invited))
  expect(SalesFlowsService.resolvePortalApplicationFlow).toHaveBeenCalledWith({
    popupId: "popup-id",
    identifier,
  })
  expect(SalesFlowsService.listPortalSalesFlows).not.toHaveBeenCalled()
})

it.each([
  403, 404,
])("does not fall back to a public flow after HTTP %s", async (status) => {
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockRejectedValue(
    apiError(status),
  )
  const { result } = renderHook(
    () => useApplicationEntryFlow("popup-id", "invited"),
    { wrapper: TestQueryProvider },
  )

  await waitFor(() => expect(result.current.data).toBeNull())
  expect(SalesFlowsService.listPortalSalesFlows).not.toHaveBeenCalled()
})

it("surfaces server failures instead of treating them as an unknown flow", async () => {
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockRejectedValue(
    apiError(500),
  )
  const { result } = renderHook(
    () => useApplicationEntryFlow("popup-id", "invited"),
    { wrapper: TestQueryProvider },
  )
  await waitFor(() => expect(result.current.isError).toBe(true))
})

it.each([
  [],
  [invited],
  [invited, { ...invited, id: "other-id" }],
])("uses only a single listed option when the URL does not select a flow: %j", async (...flows) => {
  // Vitest spreads array table rows into arguments.
  vi.mocked(SalesFlowsService.listPortalSalesFlows).mockResolvedValue({
    results: flows,
    paging: { offset: 0, limit: flows.length, total: flows.length },
  })
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockResolvedValue(
    invited,
  )
  const { result } = renderHook(
    () => useApplicationEntryFlow("popup-id", null),
    { wrapper: TestQueryProvider },
  )
  await waitFor(() => expect(result.current.isSuccess).toBe(true))
  expect(result.current.data).toEqual(flows.length === 1 ? flows[0] : null)
  if (flows.length === 1) {
    expect(SalesFlowsService.resolvePortalApplicationFlow).toHaveBeenCalledWith(
      {
        popupId: "popup-id",
        identifier: invited.id,
      },
    )
  } else {
    expect(
      SalesFlowsService.resolvePortalApplicationFlow,
    ).not.toHaveBeenCalled()
  }
})

it("does not reuse the previous flow when the URL identifier changes", async () => {
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow)
    .mockResolvedValueOnce(invited)
    .mockImplementationOnce(() => new CancelablePromise(() => {}))
  const { result, rerender } = renderHook(
    ({ identifier }) => useApplicationEntryFlow("popup-id", identifier),
    { wrapper: TestQueryProvider, initialProps: { identifier: "invited" } },
  )
  await waitFor(() => expect(result.current.data).toEqual(invited))

  rerender({ identifier: "other-flow" })

  expect(result.current.data).toBeUndefined()
  expect(result.current.isPending).toBe(true)
})

describe("schema in parallel with the entry gate", () => {
  it("starts the schema of the only listed flow before the gate answers", async () => {
    vi.mocked(SalesFlowsService.listPortalSalesFlows).mockResolvedValue({
      results: [{ ...invited, id: FLOW_ID }],
      paging: { offset: 0, limit: 1, total: 1 },
    })
    vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockReturnValue(
      pending(),
    )
    const client = createTestQueryClient()
    renderHook(() => useApplicationEntryFlow("popup-id", null), {
      wrapper: createQueryWrapper(client),
    })

    await waitFor(() =>
      expect(FormFieldsService.getPortalApplicationSchema).toHaveBeenCalledWith(
        { popupId: "popup-id", salesFlowId: FLOW_ID },
      ),
    )
    expect(SalesFlowsService.resolvePortalApplicationFlow).toHaveBeenCalled()
    // Same entry the application page reads with useApplicationSchema.
    await waitFor(() =>
      expect(
        client.getQueryData(queryKeys.formSchema.portal("popup-id", FLOW_ID)),
      ).toEqual({}),
    )
  })

  it("starts the schema at once for a flow id in the URL", async () => {
    vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockReturnValue(
      pending(),
    )
    renderHook(() => useApplicationEntryFlow("popup-id", FLOW_ID), {
      wrapper: TestQueryProvider,
    })

    await waitFor(() =>
      expect(FormFieldsService.getPortalApplicationSchema).toHaveBeenCalledWith(
        { popupId: "popup-id", salesFlowId: FLOW_ID },
      ),
    )
  })

  it("waits for the gate when the URL names the flow by slug", async () => {
    vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockResolvedValue(
      invited,
    )
    const { result } = renderHook(
      () => useApplicationEntryFlow("popup-id", "invited"),
      { wrapper: TestQueryProvider },
    )

    await waitFor(() => expect(result.current.data).toEqual(invited))
    expect(FormFieldsService.getPortalApplicationSchema).not.toHaveBeenCalled()
  })

  it("reuses a fresh portal listing already in the cache", async () => {
    vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockResolvedValue(
      { ...invited, id: FLOW_ID },
    )
    const client = createTestQueryClient()
    client.setQueryData(queryKeys.salesFlows.portal("popup-id"), [
      { ...invited, id: FLOW_ID },
    ])
    const { result } = renderHook(
      () => useApplicationEntryFlow("popup-id", null),
      { wrapper: createQueryWrapper(client) },
    )

    await waitFor(() => expect(result.current.data?.id).toBe(FLOW_ID))
    expect(SalesFlowsService.listPortalSalesFlows).not.toHaveBeenCalled()
    // The gate itself is always asked.
    expect(SalesFlowsService.resolvePortalApplicationFlow).toHaveBeenCalledWith(
      { popupId: "popup-id", identifier: FLOW_ID },
    )
  })
})
