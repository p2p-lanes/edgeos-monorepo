import { lazy } from "react"

// Recharts is most of the dashboard's weight, so the charts load in their own
// chunk. The dashboard route starts this download from its loader, which runs
// before (and in parallel with) the route component and its data queries, so
// the charts never wait for the data or the other way around.
let chartsModule: Promise<typeof import("./charts")> | undefined

export function preloadDashboardCharts() {
  chartsModule ??= import("./charts").catch((error: unknown) => {
    // Let a later render retry a failed download (e.g. a flaky network).
    chartsModule = undefined
    throw error
  })
  return chartsModule
}

export const CumulativeTrendsCharts = lazy(() =>
  preloadDashboardCharts().then((m) => ({ default: m.CumulativeTrendsCharts })),
)
export const RevenueBreakdownCharts = lazy(() =>
  preloadDashboardCharts().then((m) => ({ default: m.RevenueBreakdownCharts })),
)
export const DistributionCharts = lazy(() =>
  preloadDashboardCharts().then((m) => ({ default: m.DistributionCharts })),
)
export const ApplicationFunnelChart = lazy(() =>
  preloadDashboardCharts().then((m) => ({ default: m.ApplicationFunnelChart })),
)
