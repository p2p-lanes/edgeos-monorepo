import { renderHook, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { FormFieldsService, SalesFlowsService } from "@/client"
import { queryKeys } from "@/lib/query-keys"
import { createQueryWrapper, createTestQueryClient } from "@/test/query"
import {
  applicationEntryFlowId,
  prefetchApplicationEntry,
} from "./applicationEntryPrefetch"
import { useApplicationSchema } from "./useApplicationSchema"
import { usePortalSalesFlows } from "./usePortalSalesFlows"

vi.mock("@/client", () => ({
  SalesFlowsService: {
    listPortalSalesFlows: vi.fn(),
    resolvePortalApplicationFlow: vi.fn(),
  },
  FormFieldsService: { getPortalApplicationSchema: vi.fn() },
}))

const FLOW_ID = "0b6a3c1e-2f4d-4a5b-8c9d-0e1f2a3b4c5d"
const flow = (id: string) => ({
  id,
  slug: id,
  name: id,
  order: 0,
  type: "application" as const,
})
const schema = { base_fields: {}, custom_fields: {}, sections: [] }

function listFlows(ids: string[]) {
  vi.mocked(SalesFlowsService.listPortalSalesFlows).mockResolvedValue({
    results: ids.map(flow),
    paging: { offset: 0, limit: ids.length, total: ids.length },
  } as never)
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(FormFieldsService.getPortalApplicationSchema).mockResolvedValue(
    schema as never,
  )
})

describe("applicationEntryFlowId", () => {
  it.each([
    [null, [flow(FLOW_ID)], FLOW_ID],
    [null, [], null],
    [null, [flow(FLOW_ID), flow("other")], null],
    [null, undefined, null],
    [FLOW_ID, undefined, FLOW_ID],
    // A slug is resolved by the gate; it is not a flow id.
    ["volunteers", [flow(FLOW_ID)], null],
  ])("identifier %s with listing %j gives %s", (identifier, listed, expected) => {
    expect(applicationEntryFlowId(identifier, listed)).toBe(expected)
  })
})

describe("prefetchApplicationEntry", () => {
  it("warms the listing and the schema under the keys their hooks read", async () => {
    listFlows([FLOW_ID])
    const client = createTestQueryClient()

    await prefetchApplicationEntry(client, "popup-1")

    expect(client.getQueryData(queryKeys.salesFlows.portal("popup-1"))).toEqual(
      [flow(FLOW_ID)],
    )
    expect(
      client.getQueryData(queryKeys.formSchema.portal("popup-1", FLOW_ID)),
    ).toEqual(schema)

    // The consumers find both in the cache and do not ask again.
    const wrapper = createQueryWrapper(client)
    const flows = renderHook(() => usePortalSalesFlows("popup-1"), { wrapper })
    const form = renderHook(() => useApplicationSchema("popup-1", FLOW_ID), {
      wrapper,
    })
    await waitFor(() => expect(form.result.current.data).toEqual(schema))
    expect(flows.result.current.data).toEqual([flow(FLOW_ID)])
    expect(SalesFlowsService.listPortalSalesFlows).toHaveBeenCalledTimes(1)
    expect(FormFieldsService.getPortalApplicationSchema).toHaveBeenCalledTimes(
      1,
    )
  })

  it("never asks the entry gate", async () => {
    listFlows([FLOW_ID])

    await prefetchApplicationEntry(createTestQueryClient(), "popup-1")

    expect(
      SalesFlowsService.resolvePortalApplicationFlow,
    ).not.toHaveBeenCalled()
  })

  it.each([
    [[]],
    [[FLOW_ID, "other"]],
  ])("prefetches no schema when the page would not pick a flow: %j", async (ids) => {
    listFlows(ids)

    await prefetchApplicationEntry(createTestQueryClient(), "popup-1")

    expect(FormFieldsService.getPortalApplicationSchema).not.toHaveBeenCalled()
  })

  it("reuses a fresh listing instead of requesting it again", async () => {
    const client = createTestQueryClient()
    client.setQueryData(queryKeys.salesFlows.portal("popup-1"), [flow(FLOW_ID)])

    await prefetchApplicationEntry(client, "popup-1")

    expect(SalesFlowsService.listPortalSalesFlows).not.toHaveBeenCalled()
    expect(FormFieldsService.getPortalApplicationSchema).toHaveBeenCalledWith({
      popupId: "popup-1",
      salesFlowId: FLOW_ID,
    })
  })

  it("swallows a failed listing", async () => {
    vi.mocked(SalesFlowsService.listPortalSalesFlows).mockRejectedValue(
      new Error("offline"),
    )

    await expect(
      prefetchApplicationEntry(createTestQueryClient(), "popup-1"),
    ).resolves.toBeUndefined()
    expect(FormFieldsService.getPortalApplicationSchema).not.toHaveBeenCalled()
  })
})
