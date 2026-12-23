import { hasGatheringEnded } from "@edgeos/shared-form-ui/gathering-date"
import Image from "next/image"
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
import { Skeleton } from "../ui/skeleton"

/** The gathering's own artwork, or its initial when it has none. */
function PopupArt({
  imageUrl,
  name,
  sizes,
  className,
}: {
  imageUrl?: string | null
  name: string
  sizes: string
  className?: string
}) {
  return (
    <div
      className={cn(
        "relative flex shrink-0 items-center justify-center overflow-hidden bg-primary/10",
        className,
      )}
    >
      {imageUrl ? (
        // The name is always printed next to the artwork.
        <Image
          src={imageUrl}
          alt=""
          fill
          sizes={sizes}
          className="object-cover"
          {...imageOptimization(imageUrl)}
        />
      ) : (
        <span
          aria-hidden="true"
          className="text-4xl font-semibold text-muted-foreground"
        >
          {name.trim().charAt(0).toUpperCase() || "?"}
        </span>
      )}
    </div>
  )
}

const capitalize = (text: string) =>
  text.charAt(0).toUpperCase() + text.slice(1)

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

  // The next one first; gatherings without dates go last.
  return [...withTicket, ...appliedOnly].sort((a, b) =>
    compareOptionalDates(a.start_date, b.start_date),
  )
}

const PopupsHistory = ({
  popups,
  isLoading = false,
}: {
  popups: HumanProfileStatsPopup[]
  isLoading?: boolean
}) => {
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
          className: "bg-success-muted text-success",
        }
      case "in review":
        return {
          label: t("status.application_submitted"),
          className: "bg-info-muted text-info",
        }
      case "pending_fee":
        return {
          label: t("status.pending_fee"),
          className: "bg-warning-muted text-warning",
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
  // Latest first, so both lists start from today.
  const pastPopups = popups
    .filter((popup) => popup.ended)
    .sort((a, b) => compareOptionalDates(a.start_date, b.start_date, "desc"))

  if (isLoading) {
    return (
      <div aria-hidden="true" className="space-y-4">
        <Skeleton className="h-7 w-48" />
        <Skeleton className="h-44 w-full" />
      </div>
    )
  }

  const isOnlyUpcoming = upcomingPopups.length === 1

  return (
    <div className="space-y-10">
      <section>
        <h2 className="text-lg font-semibold tracking-tight text-foreground sm:text-xl">
          {t("profile.upcoming_popups")}
        </h2>
        {upcomingPopups.length === 0 ? (
          <p className="mt-2 text-muted-foreground">
            {t("profile.no_upcoming_events")}
          </p>
        ) : (
          <ul
            className={cn(
              "mt-4 grid grid-cols-1 gap-4",
              !isOnlyUpcoming && "lg:grid-cols-2",
            )}
          >
            {upcomingPopups.map((popup) => {
              const dates = formatPopupDates(popup.start_date, popup.end_date)
              const badge = getApplicationStatusBadge(popup.application_status)
              return (
                <li key={popup.id} className="min-w-0">
                  <Card className="flex h-full min-h-36 overflow-hidden sm:min-h-52">
                    <PopupArt
                      imageUrl={popup.image_url}
                      name={popup.name}
                      sizes="(max-width: 640px) 112px, 240px"
                      className={cn(
                        "w-28",
                        isOnlyUpcoming ? "sm:w-60" : "sm:w-40",
                      )}
                    />
                    <div className="flex min-w-0 flex-1 flex-col items-start p-4 sm:p-6">
                      <h3 className="text-lg font-semibold leading-tight tracking-tight text-foreground [overflow-wrap:anywhere] sm:text-2xl">
                        {popup.name}
                      </h3>
                      <div className="mt-2 text-sm text-muted-foreground sm:text-base">
                        {dates && <p>{dates}</p>}
                        {popup.location && <p>{capitalize(popup.location)}</p>}
                      </div>
                      <span
                        data-edgeos-part="badge"
                        className={cn(
                          "mt-auto rounded-full px-2.5 py-1 text-xs font-medium",
                          badge.className,
                        )}
                      >
                        {badge.label}
                      </span>
                    </div>
                  </Card>
                </li>
              )
            })}
          </ul>
        )}
      </section>

      {pastPopups.length > 0 && (
        <section>
          <h2 className="text-lg font-semibold tracking-tight text-foreground sm:text-xl">
            {t("profile.past_popups")}
          </h2>
          <ul className="mt-4 grid grid-cols-2 gap-x-4 gap-y-8 md:grid-cols-3 lg:grid-cols-4">
            {pastPopups.map((popup) => {
              const dates = formatPopupDates(popup.start_date, popup.end_date)
              return (
                <li key={popup.popup_id} className="min-w-0">
                  <PopupArt
                    imageUrl={popup.image_url}
                    name={popup.popup_name}
                    sizes="(max-width: 768px) 50vw, 340px"
                    className="aspect-square w-full rounded-[var(--border-radius)]"
                  />
                  <h3 className="mt-3 font-semibold leading-snug text-foreground [overflow-wrap:anywhere]">
                    {popup.popup_name}
                  </h3>
                  <div className="mt-1 text-sm text-muted-foreground">
                    {dates && <p>{dates}</p>}
                    {popup.location && <p>{capitalize(popup.location)}</p>}
                    {/* Zero means the length of stay is not on record. */}
                    {popup.total_days > 0 && (
                      <p>
                        {t("profile.days_attended", {
                          count: popup.total_days,
                        })}
                      </p>
                    )}
                  </div>
                </li>
              )
            })}
          </ul>
        </section>
      )}
    </div>
  )
}

export default PopupsHistory
