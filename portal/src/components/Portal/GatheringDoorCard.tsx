"use client"

import { useRouter } from "next/navigation"
import { useTranslation } from "react-i18next"

import { Button } from "@/components/ui/button"
import type { GatheringDoor } from "@/hooks/useGatheringDoors"

interface GatheringDoorCardProps {
  door: GatheringDoor
  popupSlug: string
  /** False when the gathering has a single door — then it goes unnamed. */
  showName: boolean
  /**
   * Hover, focus or touch of an action that opens this door's application,
   * so the caller can warm that page.
   */
  onApplicationIntent?: (flowId: string) => void
}

const STATUS_TONE: Record<GatheringDoor["status"], string> = {
  accepted: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
  "in review": "bg-amber-500/10 text-amber-600 dark:text-amber-400",
  draft: "bg-muted text-muted-foreground",
  rejected: "bg-destructive/10 text-destructive",
  withdrawn: "bg-muted text-muted-foreground",
  none: "bg-muted text-muted-foreground",
}

/**
 * One way this person is part of this gathering.
 *
 * The word "flow" never appears: a buyer has no such concept, so the card
 * shows the name the organiser gave the door — and shows nothing at all
 * when there is only one, which is almost every gathering
 * (sdd/sales-flows-rediseno).
 *
 * A rejected door keeps its card. Removing it would answer "what happened
 * to my application?" by saying nothing, and that silence is what this
 * redesign has been taking out.
 */
export function GatheringDoorCard({
  door,
  popupSlug,
  showName,
  onApplicationIntent,
}: GatheringDoorCardProps) {
  const router = useRouter()
  const { t } = useTranslation()

  const isAccepted = door.status === "accepted"
  const hasApplied = door.application !== null

  const statusLabel = t(`portal.door_status.${door.status.replace(" ", "_")}`)

  const actionLabel = isAccepted
    ? t("portal.door_action.passes")
    : hasApplied
      ? t("portal.door_action.application")
      : t("portal.door_action.apply")

  const onClick = () => {
    const flow = `?flow=${door.flowId}`
    if (isAccepted) {
      router.push(`/portal/${popupSlug}/passes${flow}`)
      return
    }
    router.push(`/portal/${popupSlug}/application${flow}`)
  }
  const onIntent =
    !isAccepted && onApplicationIntent
      ? () => onApplicationIntent(door.flowId)
      : undefined

  return (
    <div className="flex flex-col gap-3 rounded-2xl border bg-card p-5 text-card-foreground shadow-sm">
      <div className="flex items-start justify-between gap-3">
        {showName && door.name ? (
          <p className="font-semibold">{door.name}</p>
        ) : (
          <p className="font-semibold text-muted-foreground">
            {t("portal.door_generic")}
          </p>
        )}
        <span
          className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs ${STATUS_TONE[door.status]}`}
        >
          {statusLabel}
        </span>
      </div>

      {/* No party size here. People belong to the gathering, not to a door,
          so counting a door's attendee rows described where each row
          happened to be created — a family of two read as one person at one
          door and none at the other (sdd/sales-flows-rediseno). */}

      {/* A door that is not accepted yet still needs a way in, and a
          rejected or withdrawn one deliberately offers none. */}
      {door.status !== "rejected" && door.status !== "withdrawn" && (
        <Button
          onClick={onClick}
          onPointerEnter={onIntent}
          onFocus={onIntent}
          onTouchStart={onIntent}
          variant={isAccepted ? "default" : "outline"}
          className={isAccepted ? undefined : "text-card-foreground"}
        >
          {actionLabel}
        </Button>
      )}
    </div>
  )
}
