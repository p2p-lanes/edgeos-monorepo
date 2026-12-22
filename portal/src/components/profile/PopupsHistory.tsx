import { hasGatheringEnded } from "@edgeos/shared-form-ui/gathering-date"
import { Calendar, Clock, MapPin } from "lucide-react"
import Image from "next/image"
import { useTranslation } from "react-i18next"
import type {
  ApplicationPublic,
  ApplicationStatus,
  HumanProfileStatsPopup,
  PopupPublic,
} from "@/client"
import { compareOptionalDates, formatDateRange } from "@/helpers/dates"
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
      <div className={cn("relative overflow-hidden", className)}>
        <Image
          src={imageUrl}
          alt={name}
          fill
          sizes="(max-width: 768px) 100vw, 33vw"
          className="object-cover"
          {...imageOptimization(imageUrl)}
        />
      </div>
    )
  }
  return (
    <div
      className={cn(
        "flex items-center justify-center bg-gradient-to-br from-neutral-200 to-neutral-300",
        className,
      )}
    >
      <span className="text-3xl font-bold text-muted-foreground">
        {name?.charAt(0).toUpperCase() ?? "?"}
      </span>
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
  ) => formatDateRange(startDate, endDate, POPUP_HISTORY_DATE_FORMAT)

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
          className: "bg-primary/20 text-blue-800",
        }
      case "pending_fee":
        return {
          label: t("status.pending_fee"),
          className: "bg-primary/20 text-blue-800",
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
    <Card className="p-6">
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
            {upcomingPopups.map((popup) => (
              <div
                key={popup.id}
                className="flex items-center gap-4 p-4 border border-[#e2e8f0] rounded-lg"
              >
                <PopupThumb
                  imageUrl={popup.image_url}
                  name={popup.name}
                  className="w-[70px] h-[70px] rounded-lg"
                />
                <div className="flex-1">
                  <h5 className="text-xl font-semibold text-foreground mb-2">
                    {popup.name}
                  </h5>
                  <div className="flex items-center gap-4 text-xs text-[#64748b]">
                    {popup.location && (
                      <div className="flex items-center gap-1">
                        <MapPin className="w-4 h-4 text-foreground" />
                        <span className="text-sm">
                          {popup.location?.charAt(0).toUpperCase() +
                            popup.location?.slice(1)}
                        </span>
                      </div>
                    )}

                    {formatPopupDates(popup.start_date, popup.end_date) && (
                      <div className="flex items-center gap-1">
                        <Calendar className="w-4 h-4 text-foreground" />
                        <span className="text-sm">
                          {formatPopupDates(popup.start_date, popup.end_date)}
                        </span>
                      </div>
                    )}
                  </div>
                </div>
                <div
                  className={`px-3 py-1 rounded text-xs font-medium ${getApplicationStatusBadge(popup.application_status).className}`}
                >
                  {getApplicationStatusBadge(popup.application_status).label}
                </div>
              </div>
            ))}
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
                <div className="text-center text-muted-foreground p-4 col-span-3">
                  {t("profile.no_past_events")}
                </div>
              )}
              {pastPopups.map((popup) => (
                <Card key={popup.popup_id} className="p-4">
                  <div className="relative mb-3">
                    <PopupThumb
                      imageUrl={popup.image_url}
                      name={popup.popup_name}
                      className="w-full max-h-[140px] aspect-video rounded-lg"
                    />
                  </div>
                  <div>
                    <h5 className="text-lg font-semibold text-foreground mb-2">
                      {popup.popup_name}
                    </h5>
                    <div className="space-y-2 text-xs text-[#64748b] mb-4">
                      {popup.location && (
                        <div className="flex items-center gap-2">
                          <MapPin className="w-4 h-4 text-foreground" />
                          <span className="text-sm">{popup.location}</span>
                        </div>
                      )}

                      {formatPopupDates(popup.start_date, popup.end_date) && (
                        <div className="flex items-center gap-2">
                          <Calendar className="w-4 h-4 text-foreground" />
                          <span className="text-sm">
                            {formatPopupDates(popup.start_date, popup.end_date)}
                          </span>
                        </div>
                      )}

                      {/* Zero means the length of stay is not on record. */}
                      {popup.total_days > 0 && (
                        <div className="flex items-center gap-2">
                          <Clock className="w-4 h-4 text-foreground" />
                          <span className="text-sm">
                            {t("profile.days_attended", {
                              count: popup.total_days,
                            })}
                          </span>
                        </div>
                      )}
                    </div>
                  </div>
                </Card>
              ))}
            </div>
          </div>
        </div>
      </div>
    </Card>
  )
}

export default PopupsHistory
