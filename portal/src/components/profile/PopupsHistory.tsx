import { hasGatheringEnded } from "@edgeos/shared-form-ui/gathering-date"
import { Calendar, Clock, type LucideIcon, MapPin } from "lucide-react"
import Image from "next/image"
import type { ReactNode } from "react"
import { useTranslation } from "react-i18next"
import type {
  ApplicationPublic,
  ApplicationStatus,
  HumanProfileStatsPopup,
  PopupPublic,
} from "@/client"
import { compareOptionalDates, formatCompactDateRange } from "@/helpers/dates"
import { imageOptimization } from "@/lib/image-optimization"
import { isPopupEnded } from "@/lib/popup-status"
import { cn } from "@/lib/utils"
import { useApplication } from "@/providers/applicationProvider"
import { useCityProvider } from "@/providers/cityProvider"
import { Card } from "../ui/card"

function PopupThumb({
  imageUrl,
  name,
  className,
}: {
  imageUrl?: string | null
  name: string
  className?: string
}) {
  if (imageUrl) {
    return (
      <div className={cn("relative shrink-0 overflow-hidden", className)}>
        <Image
          src={imageUrl}
          alt={name}
          fill
          sizes="(max-width: 768px) 64px, 33vw"
          className="object-cover"
          {...imageOptimization(imageUrl)}
        />
      </div>
    )
  }
  return (
    <div
      className={cn(
        "flex shrink-0 items-center justify-center bg-gradient-to-br from-neutral-200 to-neutral-300",
        className,
      )}
    >
      <span className="text-2xl font-bold text-muted-foreground">
        {name?.charAt(0).toUpperCase() ?? "?"}
      </span>
    </div>
  )
}

function PopupDetail({
  icon: Icon,
  children,
}: {
  icon: LucideIcon
  children: ReactNode
}) {
  return (
    <div className="flex min-w-0 items-start gap-1.5">
      <Icon className="mt-0.5 h-4 w-4 shrink-0" />
      <span className="min-w-0 break-words">{children}</span>
    </div>
  )
}

const POPUP_HISTORY_DATE_FORMAT: Intl.DateTimeFormatOptions = {
  year: "numeric",
  month: "short",
  day: "numeric",
}

interface UpcomingPopup {
  id: string
  name: string
  start_date?: string | null
  end_date?: string | null
  location?: string | null
  image_url?: string | null
  application_status?: ApplicationStatus
}

// Someone can apply to a gathering through several flows; the application that
// got furthest is the one worth showing.
const APPLICATION_STATUS_PRIORITY: ApplicationStatus[] = [
  "accepted",
  "pending_fee",
  "in review",
  "draft",
  "rejected",
  "withdrawn",
]

function furthestStatus(
  current: ApplicationStatus | undefined,
  next: ApplicationStatus,
): ApplicationStatus {
  if (!current) return next
  return APPLICATION_STATUS_PRIORITY.indexOf(next) <
    APPLICATION_STATUS_PRIORITY.indexOf(current)
    ? next
    : current
}

/**
 * Gatherings still ahead (or running): the ones the person holds a ticket for,
 * plus the ones they have only applied to, with where that application stands.
 */
function getUpcomingPopups(
  history: HumanProfileStatsPopup[],
  applications: ApplicationPublic[],
  allPopups: PopupPublic[],
): UpcomingPopup[] {
  const statusByPopup = new Map<string, ApplicationStatus>()
  for (const { popup_id, status } of applications) {
    statusByPopup.set(
      popup_id,
      furthestStatus(statusByPopup.get(popup_id), status as ApplicationStatus),
    )
  }

  const listed = new Set(history.map((popup) => popup.popup_id))
  const withTicket = history
    .filter((popup) => !popup.ended)
    .map((popup): UpcomingPopup => {
      const status = statusByPopup.get(popup.popup_id)
      return {
        id: popup.popup_id,
        name: popup.popup_name,
        start_date: popup.start_date,
        end_date: popup.end_date,
        location: popup.location,
        image_url: popup.image_url,
        // They are going, whatever happened to an application that did not
        // lead to the ticket.
        application_status: status === "accepted" ? status : undefined,
      }
    })
  const appliedOnly = allPopups
    .filter((popup) => statusByPopup.has(popup.id) && !listed.has(popup.id))
    // Only show upcoming events. A gathering without an end date has not
    // ended yet (dates TBA), unless the organizer explicitly ended it.
    .filter(
      (popup) =>
        !isPopupEnded(popup) &&
        !hasGatheringEnded(popup.end_date, popup.timezone),
    )
    .map(
      (popup): UpcomingPopup => ({
        id: popup.id,
        name: popup.name,
        start_date: popup.start_date,
        end_date: popup.end_date,
        location: popup.location,
        image_url: popup.image_url,
        application_status: statusByPopup.get(popup.id),
      }),
    )

  // Most recent first; gatherings without dates go last.
  return [...withTicket, ...appliedOnly].sort((a, b) =>
    compareOptionalDates(a.start_date, b.start_date, "desc"),
  )
}

const PopupsHistory = ({ popups }: { popups: HumanProfileStatsPopup[] }) => {
  const { t } = useTranslation()
  const { applications } = useApplication()
  const { getPopups } = useCityProvider()

  const formatPopupDates = (
    startDate: string | null | undefined,
    endDate: string | null | undefined,
  ) => formatCompactDateRange(startDate, endDate, POPUP_HISTORY_DATE_FORMAT)

  const getApplicationStatusBadge = (status?: ApplicationStatus) => {
    switch (status) {
      case "accepted":
        return {
          label: t("status.application_approved"),
          className: "bg-green-100 text-green-800",
        }
      case "in review":
        return {
          label: t("status.application_submitted"),
          className: "bg-blue-100 text-blue-800",
        }
      case "pending_fee":
        return {
          label: t("status.pending_fee"),
          className: "bg-amber-100 text-amber-800",
        }
      case "rejected":
        return {
          label: t("status.rejected"),
          className: "bg-muted text-muted-foreground",
        }
      case "withdrawn":
        return {
          label: t("status.withdrawn"),
          className: "bg-muted text-muted-foreground",
        }
      case "draft":
        return {
          label: t("status.application_draft"),
          className: "bg-muted text-foreground",
        }
      default:
        return {
          label: t("status.upcoming"),
          className: "bg-muted text-foreground",
        }
    }
  }

  const upcomingPopups = getUpcomingPopups(
    popups,
    applications ?? [],
    getPopups(),
  )
  const pastPopups = popups
    .filter((popup) => popup.ended)
    .sort((a, b) => compareOptionalDates(a.start_date, b.start_date))

  return (
    <Card className="p-4 sm:p-6">
      <div className="mb-4">
        <h2 className="text-xl font-semibold text-foreground">
          {t("profile.popups_title")}
        </h2>
        <p className="text-sm text-muted-foreground">
          {t("profile.popups_subtitle")}
        </p>
      </div>

      <div className="py-2">
        <div className="space-y-6">
          {pastPopups.length === 0 && upcomingPopups.length === 0 && (
            <div className="text-center text-muted-foreground p-4">
              {t("profile.no_events")}
            </div>
          )}
          <div className="flex items-center gap-2 mb-4">
            <Calendar className="w-6 h-6 text-foreground" />
            <h4 className="text-md font-semibold text-foreground">
              {t("profile.upcoming_popups")}
            </h4>
          </div>
          <div className="space-y-4">
            {upcomingPopups.length === 0 && (
              <div className="text-center text-muted-foreground p-4">
                {t("profile.no_upcoming_events")}
              </div>
            )}
            {upcomingPopups.map((popup) => {
              const dates = formatPopupDates(popup.start_date, popup.end_date)
              const badge = getApplicationStatusBadge(popup.application_status)
              return (
                <div
                  key={popup.id}
                  className="flex items-start gap-3 rounded-lg border border-border p-3 sm:items-center sm:gap-4 sm:p-4"
                >
                  <PopupThumb
                    imageUrl={popup.image_url}
                    name={popup.name}
                    className="h-16 w-16 rounded-lg sm:h-[70px] sm:w-[70px]"
                  />
                  <div className="flex min-w-0 flex-1 flex-col items-start gap-2 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
                    <div className="min-w-0 max-w-full">
                      <h5 className="break-words text-base font-semibold leading-snug text-foreground sm:text-xl">
                        {popup.name}
                      </h5>
                      {(dates || popup.location) && (
                        <div className="mt-1 flex flex-col gap-1 text-sm text-muted-foreground sm:mt-2 sm:flex-row sm:flex-wrap sm:gap-x-4">
                          {dates && (
                            <PopupDetail icon={Calendar}>{dates}</PopupDetail>
                          )}
                          {popup.location && (
                            <PopupDetail icon={MapPin}>
                              {popup.location.charAt(0).toUpperCase() +
                                popup.location.slice(1)}
                            </PopupDetail>
                          )}
                        </div>
                      )}
                    </div>
                    <span
                      className={cn(
                        "shrink-0 rounded px-2 py-1 text-xs font-medium sm:px-3",
                        badge.className,
                      )}
                    >
                      {badge.label}
                    </span>
                  </div>
                </div>
              )
            })}
          </div>

          <div className="h-px w-full bg-muted" />

          <div>
            <div className="flex items-center gap-2 mb-4">
              <Clock className="w-6 h-6 text-foreground" />
              <h4 className="text-md font-semibold text-foreground">
                {t("profile.past_popups")}
              </h4>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {pastPopups.length === 0 && (
                <div className="text-center text-muted-foreground p-4 md:col-span-3">
                  {t("profile.no_past_events")}
                </div>
              )}
              {pastPopups.map((popup) => {
                const dates = formatPopupDates(popup.start_date, popup.end_date)
                return (
                  <Card
                    key={popup.popup_id}
                    className="flex items-start gap-3 p-3 md:block md:p-4"
                  >
                    <PopupThumb
                      imageUrl={popup.image_url}
                      name={popup.popup_name}
                      className="h-16 w-16 rounded-lg md:mb-3 md:aspect-video md:h-auto md:max-h-[140px] md:w-full"
                    />
                    <div className="min-w-0 flex-1">
                      <h5 className="break-words text-base font-semibold leading-snug text-foreground md:text-lg">
                        {popup.popup_name}
                      </h5>
                      <div className="mt-1 space-y-1 text-sm text-muted-foreground md:mt-2 md:space-y-2">
                        {dates && (
                          <PopupDetail icon={Calendar}>{dates}</PopupDetail>
                        )}
                        {popup.location && (
                          <PopupDetail icon={MapPin}>
                            {popup.location}
                          </PopupDetail>
                        )}
                        {/* Zero means the length of stay is not on record. */}
                        {popup.total_days > 0 && (
                          <PopupDetail icon={Clock}>
                            {t("profile.days_attended", {
                              count: popup.total_days,
                            })}
                          </PopupDetail>
                        )}
                      </div>
                    </div>
                  </Card>
                )
              })}
            </div>
          </div>
        </div>
      </div>
    </Card>
  )
}

export default PopupsHistory
