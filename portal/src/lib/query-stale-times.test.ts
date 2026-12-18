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
    // A prefetch must survive until the page opens, but not much longer.
    expect(staleTimes.entryGate).toBeGreaterThan(0)
    expect(staleTimes.entryGate).toBeLessThanOrEqual(staleTimes.default)
  })

  it.each([
    ["current human", currentHumanQueryOptions(), staleTimes.session],
    ["popups list", portalPopupsQueryOptions(), staleTimes.session],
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
      applicationSchemaQueryOptions("popup-1", "flow-1"),
      staleTimes.session,
    ],
    [
      "application entry",
      applicationEntryFlowQueryOptions("popup-1", null),
      staleTimes.entryGate,
    ],
  ])("caches the %s for its configured time", (_name, options, expected) => {
    expect(options.staleTime).toBe(expected)
  })

  it("keeps one cache entry for the current human across screens", () => {
    expect(currentHumanQueryOptions().queryKey).toEqual(
      queryKeys.profile.current,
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
