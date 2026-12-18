import { renderHook, waitFor } from "@testing-library/react"
import { beforeEach, expect, it, vi } from "vitest"
import { ApiError, FormFieldsService, SalesFlowsService } from "@/client"
import { CancelablePromise } from "@/client/core/CancelablePromise"
import { queryKeys } from "@/lib/query-keys"
import {
  createQueryWrapper,
  createTestQueryClient,
  TestQueryProvider,
} from "@/test/query"
import {
  applicationEntryFlowQueryOptions,
  useApplicationEntryFlow,
} from "./useApplicationEntryFlow"

vi.mock("@/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/client")>()),
  SalesFlowsService: {
    resolvePortalApplicationFlow: vi.fn(),
    listPortalSalesFlows: vi.fn(),
  },
  FormFieldsService: {
    getPortalApplicationSchema: vi.fn(),
  },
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

const FLOW_UUID = "4b1d7a52-7c0e-4a4b-9c7e-2f9a8c1d3e10"

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(FormFieldsService.getPortalApplicationSchema).mockResolvedValue({
    base_fields: {},
    custom_fields: {},
    sections: [],
  } as never)
})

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

it("reuses the discovery list the overview already loaded", async () => {
  const client = createTestQueryClient()
  client.setQueryData(queryKeys.salesFlows.portal("popup-id"), [invited])
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockResolvedValue(
    invited,
  )
  const { result } = renderHook(
    () => useApplicationEntryFlow("popup-id", null),
    { wrapper: createQueryWrapper(client) },
  )

  await waitFor(() => expect(result.current.data).toEqual(invited))
  expect(SalesFlowsService.listPortalSalesFlows).not.toHaveBeenCalled()
  expect(SalesFlowsService.resolvePortalApplicationFlow).toHaveBeenCalledWith({
    popupId: "popup-id",
    identifier: invited.id,
  })
})

it.each([
  ["no flow in the URL", null, invited.id],
  ["a listed flow slug", "invited", invited.id],
  ["a flow id", FLOW_UUID, FLOW_UUID],
])("starts the form schema alongside the entry gate for %s", async (_label, identifier, flowId) => {
  const client = createTestQueryClient()
  client.setQueryData(queryKeys.salesFlows.portal("popup-id"), [invited])
  // The gate never answers: the schema must not wait for it.
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockImplementation(
    () => new CancelablePromise(() => {}),
  )
  renderHook(() => useApplicationEntryFlow("popup-id", identifier), {
    wrapper: createQueryWrapper(client),
  })

  await waitFor(() =>
    expect(FormFieldsService.getPortalApplicationSchema).toHaveBeenCalledWith({
      popupId: "popup-id",
      salesFlowId: flowId,
    }),
  )
  expect(
    client.getQueryState(queryKeys.formSchema.portal("popup-id", flowId)),
  ).toBeDefined()
})

it("does not guess a schema for an identifier it cannot map to a flow id", async () => {
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockResolvedValue(
    invited,
  )
  const { result } = renderHook(
    () => useApplicationEntryFlow("popup-id", "unlisted-slug"),
    { wrapper: TestQueryProvider },
  )

  await waitFor(() => expect(result.current.data).toEqual(invited))
  expect(FormFieldsService.getPortalApplicationSchema).not.toHaveBeenCalled()
})

it("serves an entry prefetched on intent without asking again", async () => {
  const client = createTestQueryClient()
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockResolvedValue(
    invited,
  )
  await client.prefetchQuery(
    applicationEntryFlowQueryOptions("popup-id", "invited"),
  )
  expect(SalesFlowsService.resolvePortalApplicationFlow).toHaveBeenCalledTimes(
    1,
  )

  const { result } = renderHook(
    () => useApplicationEntryFlow("popup-id", "invited"),
    { wrapper: createQueryWrapper(client) },
  )

  expect(result.current.data).toEqual(invited)
  expect(result.current.isFetching).toBe(false)
  expect(SalesFlowsService.resolvePortalApplicationFlow).toHaveBeenCalledTimes(
    1,
  )
})
