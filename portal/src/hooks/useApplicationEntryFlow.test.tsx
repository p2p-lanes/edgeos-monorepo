import { QueryCache, QueryClient } from "@tanstack/react-query"
import { act, renderHook, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError, FormFieldsService, SalesFlowsService } from "@/client"
import { CancelablePromise } from "@/client/core/CancelablePromise"
import {
  resolveRequestLanguage,
  setActiveRequestLanguage,
} from "@/lib/language-storage"
import { queryKeys } from "@/lib/query-keys"
import {
  createQueryWrapper,
  createTestQueryClient,
  TestQueryProvider,
} from "@/test/query"
import { useApplicationEntryFlow } from "./useApplicationEntryFlow"
import { useApplicationSchema } from "./useApplicationSchema"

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

type Gate = Awaited<
  ReturnType<typeof SalesFlowsService.resolvePortalApplicationFlow>
>
type SchemaResponse = Awaited<
  ReturnType<typeof FormFieldsService.getPortalApplicationSchema>
>

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (error: unknown) => void
  const promise = new CancelablePromise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

/** What the application page does: the gate first, then the schema query. */
function useApplicationPage(identifier: string | null) {
  const entry = useApplicationEntryFlow("popup-id", identifier)
  const schema = useApplicationSchema(
    "popup-id",
    entry.isSuccess ? (entry.data?.id ?? null) : null,
  )
  return { entry, schema }
}

const schemaKey = queryKeys.formSchema.portal("popup-id", FLOW_ID)
const accepted = { ...invited, id: FLOW_ID }
const flush = () => act(() => new Promise((resolve) => setTimeout(resolve, 0)))

describe("schema in parallel with the entry gate", () => {
  let gateCalls: ReturnType<typeof deferred<Gate>>[]
  let schemaCalls: (ReturnType<typeof deferred<SchemaResponse>> & {
    language: string | null
  })[]

  beforeEach(() => {
    gateCalls = []
    schemaCalls = []
    vi.mocked(
      SalesFlowsService.resolvePortalApplicationFlow,
    ).mockImplementation(() => {
      const call = deferred<Gate>()
      gateCalls.push(call)
      return call.promise
    })
    vi.mocked(FormFieldsService.getPortalApplicationSchema).mockImplementation(
      () => {
        const call = deferred<SchemaResponse>()
        schemaCalls.push({ ...call, language: resolveRequestLanguage() })
        return call.promise
      },
    )
  })

  afterEach(() => {
    setActiveRequestLanguage(null)
    localStorage.clear()
  })

  it("asks for the only listed flow's schema before the gate answers", async () => {
    vi.mocked(SalesFlowsService.listPortalSalesFlows).mockResolvedValue({
      results: [accepted],
      paging: { offset: 0, limit: 1, total: 1 },
    })
    const client = createTestQueryClient()
    const { result } = renderHook(() => useApplicationPage(null), {
      wrapper: createQueryWrapper(client),
    })

    await waitFor(() => expect(schemaCalls).toHaveLength(1))
    expect(gateCalls).toHaveLength(1)
    expect(FormFieldsService.getPortalApplicationSchema).toHaveBeenCalledWith({
      popupId: "popup-id",
      salesFlowId: FLOW_ID,
    })

    schemaCalls[0].resolve({ base_fields: {} })
    gateCalls[0].resolve(accepted)

    await waitFor(() =>
      expect(result.current.schema.data).toEqual({ base_fields: {} }),
    )
    // The page read the seeded entry instead of asking again.
    expect(schemaCalls).toHaveLength(1)
  })

  it("asks at once for a flow id in the URL", async () => {
    renderHook(() => useApplicationPage(FLOW_ID), {
      wrapper: TestQueryProvider,
    })

    await waitFor(() => expect(schemaCalls).toHaveLength(1))
    expect(gateCalls).toHaveLength(1)
  })

  it("waits for the gate when the URL names the flow by slug", async () => {
    const { result } = renderHook(() => useApplicationPage("invited"), {
      wrapper: TestQueryProvider,
    })
    await waitFor(() => expect(gateCalls).toHaveLength(1))
    expect(schemaCalls).toHaveLength(0)

    gateCalls[0].resolve(accepted)

    await waitFor(() => expect(schemaCalls).toHaveLength(1))
    schemaCalls[0].resolve({})
    await waitFor(() => expect(result.current.schema.data).toEqual({}))
  })

  it("renders the new language when the language switches while both are pending", async () => {
    setActiveRequestLanguage("en")
    const client = createTestQueryClient()
    const { result } = renderHook(() => useApplicationPage(FLOW_ID), {
      wrapper: createQueryWrapper(client),
    })
    await waitFor(() => expect(schemaCalls).toHaveLength(1))
    expect(schemaCalls[0].language).toBe("en")

    // What the language provider does on a switch.
    act(() => {
      setActiveRequestLanguage("es")
      void client.invalidateQueries()
    })
    // The gate answers and the English schema lands after the switch.
    for (const call of gateCalls) call.resolve(accepted)
    schemaCalls[0].resolve({ language: "en" })
    await flush()

    // Whatever is asked from here on carries the new language.
    for (let i = 0; i < 5 && !result.current.schema.data; i++) {
      for (const call of gateCalls) call.resolve(accepted)
      for (const call of schemaCalls.slice(1)) {
        call.resolve({ language: call.language })
      }
      await flush()
    }

    expect(result.current.schema.data).toEqual({ language: "es" })
    expect(client.getQueryData(schemaKey)).toEqual({ language: "es" })
  })

  it("caches nothing for a flow the gate refuses", async () => {
    const client = createTestQueryClient()
    const { result } = renderHook(
      () => useApplicationEntryFlow("popup-id", FLOW_ID),
      { wrapper: createQueryWrapper(client) },
    )
    await waitFor(() => expect(schemaCalls).toHaveLength(1))

    gateCalls[0].reject(apiError(404))
    schemaCalls[0].resolve({ base_fields: {} })

    await waitFor(() => expect(result.current.data).toBeNull())
    await flush()
    expect(client.getQueryCache().find({ queryKey: schemaKey })).toBeUndefined()
  })

  it("leaves auth alone when the schema of a refused flow gets a 401", async () => {
    localStorage.setItem("token", "session-token")
    const onError = vi.fn()
    const client = new QueryClient({
      queryCache: new QueryCache({ onError }),
      defaultOptions: { queries: { retry: false } },
    })
    const { result } = renderHook(
      () => useApplicationEntryFlow("popup-id", FLOW_ID),
      { wrapper: createQueryWrapper(client) },
    )
    await waitFor(() => expect(schemaCalls).toHaveLength(1))

    gateCalls[0].reject(apiError(404))
    await waitFor(() => expect(result.current.data).toBeNull())
    schemaCalls[0].reject(apiError(401))
    await flush()

    expect(onError).not.toHaveBeenCalled()
    expect(localStorage.getItem("token")).toBe("session-token")
    expect(schemaCalls).toHaveLength(1)
  })

  it("falls back to the page's schema query when the early request fails", async () => {
    const { result } = renderHook(() => useApplicationPage(FLOW_ID), {
      wrapper: TestQueryProvider,
    })
    await waitFor(() => expect(schemaCalls).toHaveLength(1))

    schemaCalls[0].reject(apiError(500))
    gateCalls[0].resolve(accepted)

    await waitFor(() => expect(result.current.entry.data).toEqual(accepted))
    await waitFor(() => expect(schemaCalls).toHaveLength(2))
    schemaCalls[1].resolve({ base_fields: {} })
    await waitFor(() =>
      expect(result.current.schema.data).toEqual({ base_fields: {} }),
    )
  })

  it("makes one schema request for an uppercase flow id", async () => {
    const { result } = renderHook(
      () => useApplicationPage(FLOW_ID.toUpperCase()),
      { wrapper: TestQueryProvider },
    )
    await waitFor(() => expect(schemaCalls).toHaveLength(1))
    expect(FormFieldsService.getPortalApplicationSchema).toHaveBeenCalledWith({
      popupId: "popup-id",
      salesFlowId: FLOW_ID,
    })

    schemaCalls[0].resolve({ base_fields: {} })
    gateCalls[0].resolve(accepted)

    await waitFor(() =>
      expect(result.current.schema.data).toEqual({ base_fields: {} }),
    )
    await flush()
    expect(schemaCalls).toHaveLength(1)
  })
})

describe("discovery", () => {
  it("is fetched on entry even when the home's listing is cached", async () => {
    vi.mocked(SalesFlowsService.listPortalSalesFlows).mockResolvedValue({
      results: [],
      paging: { offset: 0, limit: 0, total: 0 },
    })
    const client = createTestQueryClient()
    // The popup home's listing still says one flow; it may be outdated.
    client.setQueryData(queryKeys.salesFlows.portal("popup-id"), [accepted])
    const { result } = renderHook(
      () => useApplicationEntryFlow("popup-id", null),
      { wrapper: createQueryWrapper(client) },
    )

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(SalesFlowsService.listPortalSalesFlows).toHaveBeenCalledTimes(1)
    expect(result.current.data).toBeNull()
    expect(
      SalesFlowsService.resolvePortalApplicationFlow,
    ).not.toHaveBeenCalled()
    expect(FormFieldsService.getPortalApplicationSchema).not.toHaveBeenCalled()
  })

  it("keeps listing attempts to the entry query's own retries", async () => {
    vi.mocked(SalesFlowsService.listPortalSalesFlows).mockRejectedValue(
      apiError(500),
    )
    // Same retry policy as QueryProvider's production client (not exported);
    // no delay between attempts so the test stays fast.
    const client = createTestQueryClient({
      queries: {
        retry: (failureCount, error) => {
          if (error instanceof ApiError && error.status === 401) return false
          return failureCount < 3
        },
        retryDelay: 0,
      },
    })
    const { result } = renderHook(
      () => useApplicationEntryFlow("popup-id", null),
      { wrapper: createQueryWrapper(client) },
    )

    await waitFor(() => expect(result.current.isError).toBe(true))
    // One request per attempt: the first plus three retries.
    expect(SalesFlowsService.listPortalSalesFlows).toHaveBeenCalledTimes(4)
  })
})
