import { beforeEach, describe, expect, it, vi } from "vitest"
import {
  ApplicationsService,
  FormFieldsService,
  PaymentsService,
  SalesFlowsService,
} from "@/client"
import { queryKeys } from "@/lib/query-keys"
import { createTestQueryClient } from "@/test/query"
import {
  prefetchApplicationPage,
  prefetchPortalRouteData,
} from "./portalRoutePrefetch"

vi.mock("@/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/client")>()),
  ApplicationsService: { listMyApplications: vi.fn() },
  FormFieldsService: { getPortalApplicationSchema: vi.fn() },
  PaymentsService: { listMyPaymentsByPopup: vi.fn() },
  SalesFlowsService: {
    listPortalSalesFlows: vi.fn(),
    resolvePortalApplicationFlow: vi.fn(),
  },
}))

const popup = { id: "popup-1", slug: "summit" }
const flow = {
  id: "flow-1",
  slug: "attendee",
  name: "Attendee",
  order: 0,
  type: "application" as const,
  requires_application_fee: false,
  application_fee_amount: null,
  application_layout: "single_page" as const,
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(ApplicationsService.listMyApplications).mockResolvedValue({
    results: [],
  } as never)
  vi.mocked(FormFieldsService.getPortalApplicationSchema).mockResolvedValue({
    sections: [],
  } as never)
  vi.mocked(PaymentsService.listMyPaymentsByPopup).mockResolvedValue({
    results: [],
  } as never)
  vi.mocked(SalesFlowsService.listPortalSalesFlows).mockResolvedValue({
    results: [flow],
  } as never)
  vi.mocked(SalesFlowsService.resolvePortalApplicationFlow).mockResolvedValue(
    flow,
  )
})

describe("prefetchApplicationPage", () => {
  it("warms the keys the application page reads, scoped to the popup", async () => {
    const client = createTestQueryClient()

    await prefetchApplicationPage(client, popup.id)

    expect(client.getQueryData(queryKeys.applications.mine())).toEqual([])
    expect(
      client.getQueryData(
        queryKeys.salesFlows.applicationEntry(popup.id, null),
      ),
    ).toEqual(flow)
    expect(client.getQueryData(queryKeys.salesFlows.portal(popup.id))).toEqual([
      flow,
    ])
    expect(
      client.getQueryData(queryKeys.formSchema.portal(popup.id, flow.id)),
    ).toEqual({ sections: [] })
    expect(FormFieldsService.getPortalApplicationSchema).toHaveBeenCalledTimes(
      1,
    )
  })

  it("asks for nothing again while the prefetched data is fresh", async () => {
    const client = createTestQueryClient()
    await prefetchApplicationPage(client, popup.id)
    await prefetchApplicationPage(client, popup.id)

    expect(ApplicationsService.listMyApplications).toHaveBeenCalledTimes(1)
    expect(SalesFlowsService.listPortalSalesFlows).toHaveBeenCalledTimes(1)
    expect(
      SalesFlowsService.resolvePortalApplicationFlow,
    ).toHaveBeenCalledTimes(1)
    expect(FormFieldsService.getPortalApplicationSchema).toHaveBeenCalledTimes(
      1,
    )
  })

  it("starts the schema from a cached entry", async () => {
    const client = createTestQueryClient()
    client.setQueryData(
      queryKeys.salesFlows.applicationEntry(popup.id, "attendee"),
      flow,
    )

    await prefetchApplicationPage(client, popup.id, "attendee")

    expect(
      SalesFlowsService.resolvePortalApplicationFlow,
    ).not.toHaveBeenCalled()
    expect(FormFieldsService.getPortalApplicationSchema).toHaveBeenCalledWith({
      popupId: popup.id,
      salesFlowId: flow.id,
    })
  })

  it("does not load a schema for a door the gate keeps closed", async () => {
    const client = createTestQueryClient()
    client.setQueryData(
      queryKeys.salesFlows.applicationEntry(popup.id, "closed"),
      null,
    )

    await prefetchApplicationPage(client, popup.id, "closed")

    expect(FormFieldsService.getPortalApplicationSchema).not.toHaveBeenCalled()
  })
})

describe("prefetchPortalRouteData", () => {
  it("warms the payments of the popup in use for its Payments page", async () => {
    const client = createTestQueryClient()

    await prefetchPortalRouteData(client, "/portal/summit/orders", popup)

    expect(PaymentsService.listMyPaymentsByPopup).toHaveBeenCalledWith(
      expect.objectContaining({ popupId: popup.id }),
    )
    expect(client.getQueryData(queryKeys.payments.byPopup(popup.id))).toEqual(
      [],
    )
  })

  it("warms the application page for the flow the link names", async () => {
    const client = createTestQueryClient()

    await prefetchPortalRouteData(
      client,
      "/portal/summit/application?flow=attendee",
      popup,
    )

    expect(SalesFlowsService.resolvePortalApplicationFlow).toHaveBeenCalledWith(
      { popupId: popup.id, identifier: "attendee" },
    )
  })

  it.each([
    "/portal/summit/passes",
    "/portal/summit/events",
    // Another popup's page: never warm it with this popup's data.
    "/portal/other/orders",
  ])("leaves %s alone", async (path) => {
    const client = createTestQueryClient()

    await prefetchPortalRouteData(client, path, popup)

    expect(PaymentsService.listMyPaymentsByPopup).not.toHaveBeenCalled()
    expect(
      SalesFlowsService.resolvePortalApplicationFlow,
    ).not.toHaveBeenCalled()
  })
})
