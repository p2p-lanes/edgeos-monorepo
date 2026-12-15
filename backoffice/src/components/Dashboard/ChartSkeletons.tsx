// Loading placeholders for the dashboard charts. They live apart from the
// chart components so the dashboard can show them while the Recharts chunk
// is still downloading: the same markup is used for "chunk loading" and
// "data loading", so the layout does not shift when either one finishes.
import { Card, CardContent, CardHeader } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"

export function CumulativeTrendsChartsSkeleton() {
  return (
    <div className="grid gap-4 @2xl/dashboard:grid-cols-2">
      {Array.from({ length: 2 }).map((_, i) => (
        <Card key={`trend-skeleton-${i.toString()}`}>
          <CardHeader>
            <Skeleton className="h-5 w-40" />
            <Skeleton className="h-3 w-56" />
          </CardHeader>
          <CardContent>
            <Skeleton className="h-[260px] w-full" />
          </CardContent>
        </Card>
      ))}
    </div>
  )
}

export function RevenueBreakdownChartsSkeleton() {
  return (
    <div className="grid gap-4 @2xl/dashboard:grid-cols-2">
      {Array.from({ length: 2 }).map((_, i) => (
        <Card key={`revenue-skeleton-${i.toString()}`}>
          <CardHeader>
            <Skeleton className="h-5 w-40" />
          </CardHeader>
          <CardContent>
            <Skeleton className="h-[280px] w-full" />
          </CardContent>
        </Card>
      ))}
    </div>
  )
}

export function DistributionChartsSkeleton() {
  return (
    <div className="grid gap-4 @2xl/dashboard:grid-cols-2 @5xl/dashboard:grid-cols-3">
      {Array.from({ length: 3 }).map((_, i) => (
        <Card key={`dist-skeleton-${i.toString()}`}>
          <CardHeader>
            <Skeleton className="h-5 w-32" />
          </CardHeader>
          <CardContent>
            <Skeleton className="h-[200px] w-full" />
          </CardContent>
        </Card>
      ))}
    </div>
  )
}

export function ApplicationFunnelChartSkeleton() {
  return (
    <Card>
      <CardHeader>
        <Skeleton className="h-5 w-40" />
        <Skeleton className="h-3 w-56" />
      </CardHeader>
      <CardContent>
        <Skeleton className="h-[220px] w-full" />
      </CardContent>
    </Card>
  )
}
