import { describe, expect, it } from "vitest"
import { myGroupsQueryOptions } from "@/components/Sidebar/hooks/useGetGroups"
import { currentHumanQueryOptions } from "@/hooks/currentHumanQuery"
import { applicationEntryFlowQueryOptions } from "@/hooks/useApplicationEntryFlow"
import { applicationSchemaQueryOptions } from "@/hooks/useApplicationSchema"
import { myApplicationsQueryOptions } from "@/hooks/useGetApplications"
import { portalPopupsQueryOptions } from "@/hooks/useGetPopups"
import { humanPaymentsQueryOptions } from "@/hooks/useHumanPaymentsQuery"
import { portalSalesFlowsQueryOptions } from "@/hooks/usePortalSalesFlows"
import { queryKeys } from "@/lib/query-keys"
import { staleTimes } from "./query-stale-times"

describe("staleTimes", () => {
  it("keeps session data cached longer than the client default", () => {
    expect(staleTimes.session).toBeGreaterThan(staleTimes.default)
    expect(staleTimes.applications).toBeGreaterThan(staleTimes.default)
    expect(staleTimes.payments).toBeGreaterThan(staleTimes.default)
    // Only holds off repeated intent prefetches; the page always rechecks.
    expect(staleTimes.entryGatePrefetch).toBeLessThanOrEqual(10_000)
  })

  it.each([
    ["current human", currentHumanQueryOptions(), staleTimes.session],
    ["popups list", portalPopupsQueryOptions("en"), staleTimes.session],
    ["my groups", myGroupsQueryOptions(), staleTimes.session],
    ["my applications", myApplicationsQueryOptions(), staleTimes.applications],
    ["payments", humanPaymentsQueryOptions("popup-1"), staleTimes.payments],
    [
      "sales-flow discovery",
      portalSalesFlowsQueryOptions("popup-1"),
      staleTimes.session,
    ],
    [
      "form schema",
      applicationSchemaQueryOptions("popup-1", "flow-1", "en"),
      staleTimes.session,
    ],
    // The gate is checked again every time the page opens.
    ["application entry", applicationEntryFlowQueryOptions("popup-1", null), 0],
  ])("caches the %s for its configured time", (_name, options, expected) => {
    expect(options.staleTime).toBe(expected)
  })

  it("keeps one cache entry for the current human across screens", () => {
    expect(currentHumanQueryOptions().queryKey).toEqual(
      queryKeys.profile.current,
    )
  })

  it("labels translated data with its request language", () => {
    expect(portalPopupsQueryOptions("en").queryKey).not.toEqual(
      portalPopupsQueryOptions("es").queryKey,
    )
    expect(
      applicationSchemaQueryOptions("popup-1", "flow-1", "en").queryKey,
    ).not.toEqual(
      applicationSchemaQueryOptions("popup-1", "flow-1", "es").queryKey,
    )
  })

  it("keys each payments page separately, and shares the default page", () => {
    expect(
      humanPaymentsQueryOptions("popup-1", { limit: 50 }).queryKey,
    ).not.toEqual(humanPaymentsQueryOptions("popup-1").queryKey)
    expect(humanPaymentsQueryOptions("popup-1").queryKey).toEqual(
      humanPaymentsQueryOptions("popup-1", { limit: 100, offset: 0 }).queryKey,
    )
  })

  it("scopes popup data by popup id", () => {
    expect(humanPaymentsQueryOptions("a").queryKey).not.toEqual(
      humanPaymentsQueryOptions("b").queryKey,
    )
    expect(portalSalesFlowsQueryOptions("a").queryKey).not.toEqual(
      portalSalesFlowsQueryOptions("b").queryKey,
    )
    expect(applicationEntryFlowQueryOptions("a", null).queryKey).not.toEqual(
      applicationEntryFlowQueryOptions("b", null).queryKey,
    )
  })
})
