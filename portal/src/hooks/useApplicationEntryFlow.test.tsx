import { onlineManager } from "@tanstack/react-query"
import { renderHook, waitFor } from "@testing-library/react"
import { beforeEach, expect, it, vi } from "vitest"
import { ApiError, FormFieldsService, SalesFlowsService } from "@/client"
import { CancelablePromise } from "@/client/core/CancelablePromise"
import {
  useFreshQueryResolution,
  useInitialQueryResolution,
} from "@/lib/initial-query-resolution"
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
    client.getQueryState(queryKeys.formSchema.portal("popup-id", flowId, null)),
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

it("checks the gate again when the page opens after a finished prefetch", async () => {
  const client = createTestQueryClient()
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockResolvedValue(
    invited,
  )
  await client.prefetchQuery(
    applicationEntryFlowQueryOptions("popup-id", "invited"),
  )

  renderHook(() => useApplicationEntryFlow("popup-id", "invited"), {
    wrapper: createQueryWrapper(client),
  })

  await waitFor(() =>
    expect(
      SalesFlowsService.resolvePortalApplicationFlow,
    ).toHaveBeenCalledTimes(2),
  )
})

it("uses a prefetch still in flight as the page's own gate check", async () => {
  const client = createTestQueryClient()
  let answer: (flow: typeof invited) => void = () => {}
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockImplementation(
    () =>
      new CancelablePromise((resolve) => {
        answer = resolve
      }),
  )
  void client.prefetchQuery(
    applicationEntryFlowQueryOptions("popup-id", "invited"),
  )

  const { result } = renderHook(
    () => {
      const query = useApplicationEntryFlow("popup-id", "invited")
      return {
        query,
        loading: useInitialQueryResolution("entry", query),
      }
    },
    { wrapper: createQueryWrapper(client) },
  )
  expect(result.current.loading).toBe(true)
  answer(invited)

  await waitFor(() => expect(result.current.loading).toBe(false))
  expect(result.current.query.data).toEqual(invited)
  expect(SalesFlowsService.resolvePortalApplicationFlow).toHaveBeenCalledOnce()
})

it("never presents a cached open door as resolved while the gate now says closed", async () => {
  const client = createTestQueryClient()
  client.setQueryData(
    queryKeys.salesFlows.applicationEntry("popup-id", "invited"),
    invited,
  )
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockRejectedValue(
    apiError(403),
  )
  const seen: Array<{ loading: boolean; data: unknown }> = []

  const { result } = renderHook(
    () => {
      const query = useApplicationEntryFlow("popup-id", "invited")
      const loading = useInitialQueryResolution("entry", query)
      seen.push({ loading, data: query.data })
      return { query, loading }
    },
    { wrapper: createQueryWrapper(client) },
  )

  await waitFor(() => expect(result.current.loading).toBe(false))
  expect(result.current.query.data).toBeNull()
  // The form renders only once loading is false: never with the old door.
  expect(seen.filter((s) => !s.loading && s.data)).toEqual([])
})

it("does not keep a refusal: reopening asks the gate again", async () => {
  const client = createTestQueryClient()
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow)
    .mockRejectedValueOnce(apiError(403))
    .mockResolvedValueOnce(invited)
  const first = renderHook(
    () => useApplicationEntryFlow("popup-id", "invited"),
    { wrapper: createQueryWrapper(client) },
  )
  await waitFor(() => expect(first.result.current.data).toBeNull())
  first.unmount()

  const second = renderHook(
    () => useApplicationEntryFlow("popup-id", "invited"),
    { wrapper: createQueryWrapper(client) },
  )

  await waitFor(() => expect(second.result.current.data).toEqual(invited))
})

it.each([
  ["no listed flow", []],
  ["several listed flows", [invited, { ...invited, id: "other-id" }]],
])("asks for the list again before concluding from a cached %s", async (_label, cached) => {
  const client = createTestQueryClient()
  client.setQueryData(queryKeys.salesFlows.portal("popup-id"), cached)
  vi.mocked(SalesFlowsService.listPortalSalesFlows).mockResolvedValue({
    results: [invited],
    paging: { offset: 0, limit: 1, total: 1 },
  })
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockResolvedValue(
    invited,
  )

  const { result } = renderHook(
    () => useApplicationEntryFlow("popup-id", null),
    { wrapper: createQueryWrapper(client) },
  )

  await waitFor(() => expect(result.current.data).toEqual(invited))
  expect(SalesFlowsService.listPortalSalesFlows).toHaveBeenCalledOnce()
})

it("asks for the list again when the gate refuses the cached door", async () => {
  const client = createTestQueryClient()
  const current = { ...invited, id: "current-id", slug: "current" }
  client.setQueryData(queryKeys.salesFlows.portal("popup-id"), [invited])
  vi.mocked(SalesFlowsService.listPortalSalesFlows).mockResolvedValue({
    results: [current],
    paging: { offset: 0, limit: 1, total: 1 },
  })
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockImplementation(
    (({ identifier }: { identifier: string }) =>
      identifier === current.id
        ? Promise.resolve(current)
        : Promise.reject(apiError(403))) as never,
  )

  const { result } = renderHook(
    () => useApplicationEntryFlow("popup-id", null),
    { wrapper: createQueryWrapper(client) },
  )

  await waitFor(() => expect(result.current.data).toEqual(current))
  expect(SalesFlowsService.listPortalSalesFlows).toHaveBeenCalledOnce()
})

function renderGate(client: ReturnType<typeof createTestQueryClient>) {
  const seen: Array<{ gate: string; data: unknown }> = []
  const view = renderHook(
    () => {
      const query = useApplicationEntryFlow("popup-id", "invited")
      const gate = useFreshQueryResolution("entry", query)
      seen.push({ gate, data: query.data })
      return { query, gate }
    },
    { wrapper: createQueryWrapper(client) },
  )
  return { ...view, seen }
}

it("treats a failed recheck of a cached open door as failed, never as ready", async () => {
  const client = createTestQueryClient()
  client.setQueryData(
    queryKeys.salesFlows.applicationEntry("popup-id", "invited"),
    invited,
  )
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockRejectedValue(
    apiError(500),
  )

  const { result, seen } = renderGate(client)

  await waitFor(() => expect(result.current.gate).toBe("failed"))
  // The cached door is still in the query, but this visit never used it.
  expect(result.current.query.data).toEqual(invited)
  expect(seen.some((s) => s.gate === "ready")).toBe(false)
})

it("treats a cached open door as offline, never as ready, without a network", async () => {
  const client = createTestQueryClient()
  client.setQueryData(
    queryKeys.salesFlows.applicationEntry("popup-id", "invited"),
    invited,
  )
  onlineManager.setOnline(false)
  try {
    const { result, seen } = renderGate(client)

    await waitFor(() => expect(result.current.gate).toBe("offline"))
    expect(seen.some((s) => s.gate === "ready")).toBe(false)
    expect(
      SalesFlowsService.resolvePortalApplicationFlow,
    ).not.toHaveBeenCalled()
  } finally {
    onlineManager.setOnline(true)
  }
})
