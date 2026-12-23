import { useTranslation } from "react-i18next"
import type { HumanProfileStats } from "@/client"
import { cn } from "@/lib/utils"
import { useTenant } from "@/providers/tenantProvider"
import { Skeleton } from "../ui/skeleton"

interface Figure {
  label: string
  value: number
  hint?: string
}

/** What the person has done so far, as the closing strip of their card. */
const ProfileFigures = ({
  stats,
  isLoading,
}: {
  stats: HumanProfileStats | null
  isLoading: boolean
}) => {
  const { t } = useTranslation()
  const { tenant } = useTenant()

  if (isLoading) {
    return (
      <div
        aria-hidden="true"
        className="grid gap-6 border-t border-border p-4 sm:grid-cols-3 sm:p-6"
      >
        {["popups", "days", "events"].map((figure) => (
          <Skeleton key={figure} className="h-12 sm:h-28" />
        ))}
      </div>
    )
  }
  if (!stats) return null

  const attended = stats.popups.filter((popup) => popup.ended).length
  // Everything that has not ended, as in the list below: a gathering already
  // running or without dates yet is not attended, but must not go missing.
  const upcoming = stats.popups.length - attended

  const figures: Figure[] = [
    {
      label: t("profile.popups_attended"),
      value: attended,
      hint:
        upcoming > 0
          ? t("profile.upcoming_popups_count", { count: upcoming })
          : undefined,
    },
    {
      label: t("profile.days_at_tenant", { tenant: tenant?.name }),
      value: stats.total_days,
    },
    {
      label: t("profile.calendar_events_attended"),
      value: stats.events_attended ?? 0,
      hint: stats.top_event_theme
        ? t("profile.top_event_theme", { theme: stats.top_event_theme })
        : undefined,
    },
    {
      label: t("profile.calendar_events_hosted"),
      value: stats.events_hosted ?? 0,
      hint: t("profile.hosted_people_count", {
        count: stats.hosted_attendees_count ?? 0,
      }),
    },
    // A zero says nothing about the person.
  ].filter((figure) => figure.value > 0)

  if (figures.length === 0) return null

  return (
    <div
      className={cn(
        "grid grid-cols-1 divide-y divide-border border-t border-border",
        figures.length === 2 && "sm:grid-cols-2 sm:divide-x sm:divide-y-0",
        figures.length === 3 && "sm:grid-cols-3 sm:divide-x sm:divide-y-0",
        figures.length === 4 &&
          "sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-4 lg:divide-x",
      )}
    >
      {figures.map((figure) => (
        // Beside its label on phones, above it from `sm` up.
        <div
          key={figure.label}
          className="grid min-w-0 grid-cols-[5.5rem_1fr] content-center items-center gap-x-3 px-4 py-4 sm:grid-cols-1 sm:content-start sm:p-6"
        >
          <p
            className={cn(
              "text-5xl font-semibold leading-none tracking-tighter text-foreground sm:row-span-1 sm:mb-3 sm:text-6xl",
              figure.hint && "row-span-2",
            )}
          >
            {figure.value}
          </p>
          <p className="font-medium leading-snug text-foreground">
            {figure.label}
          </p>
          {figure.hint && (
            <p className="text-sm text-muted-foreground">{figure.hint}</p>
          )}
        </div>
      ))}
    </div>
  )
}

export default ProfileFigures
