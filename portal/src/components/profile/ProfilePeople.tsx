import Image from "next/image"
import { type PointerEvent, useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import type { HumanProfileStats } from "@/client"
import { imageOptimization } from "@/lib/image-optimization"
import { cn } from "@/lib/utils"
import { Popover, PopoverContent, PopoverTrigger } from "../ui/popover"

// One per place in the list, so no two people in it share a colour. They keep
// people apart while hardly anyone has a photo.
const AVATAR_COLORS = [
  "bg-sky-700",
  "bg-orange-700",
  "bg-emerald-700",
  "bg-purple-700",
  "bg-pink-700",
]

const getInitials = (name: string) =>
  name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part.charAt(0).toUpperCase())
    .join("") || "?"

type ProfileStatsPerson = NonNullable<
  HumanProfileStats["most_shared_attendees"]
>[number]

// Long enough to cross the gap between the person and their popover.
const HOVER_CLOSE_DELAY_MS = 150

function Person({
  person,
  avatarColor,
  countLabel,
  stacked,
}: {
  person: ProfileStatsPerson
  avatarColor: string
  countLabel: string
  /** Name under the avatar from `lg` up, instead of beside it. */
  stacked: boolean
}) {
  const { t, i18n } = useTranslation()
  // A mouse previews the list on hover; a click or tap pins it open.
  const [mode, setMode] = useState<"closed" | "hover" | "pinned">("closed")
  const closeTimer = useRef<ReturnType<typeof setTimeout>>(undefined)
  useEffect(() => () => clearTimeout(closeTimer.current), [])
  const wasPinned = useRef(false)
  useEffect(() => {
    if (mode !== "closed") wasPinned.current = mode === "pinned"
  }, [mode])
  const sharedEvents = person.shared_events ?? []
  const layoutClass = cn(
    "flex w-full min-w-0 items-center gap-3 text-left",
    stacked && "lg:flex-col lg:items-start",
  )
  const content = (
    <>
      <span
        aria-hidden="true"
        className={cn(
          "relative flex size-12 shrink-0 items-center justify-center overflow-hidden rounded-full text-sm font-semibold text-white",
          avatarColor,
        )}
      >
        {person.picture_url ? (
          <Image
            src={person.picture_url}
            alt=""
            fill
            sizes="48px"
            className="object-cover"
            {...imageOptimization(person.picture_url)}
          />
        ) : (
          getInitials(person.name)
        )}
      </span>
      <span className="min-w-0">
        <span className="block font-medium leading-snug text-foreground [overflow-wrap:anywhere]">
          {person.name}
        </span>
        <span className="block text-sm text-muted-foreground">
          {countLabel}
        </span>
      </span>
    </>
  )

  if (sharedEvents.length === 0) {
    return <div className={layoutClass}>{content}</div>
  }

  const hoverHandlers = {
    onPointerEnter: (event: PointerEvent) => {
      if (event.pointerType !== "mouse") return
      clearTimeout(closeTimer.current)
      setMode((current) => (current === "closed" ? "hover" : current))
    },
    onPointerLeave: (event: PointerEvent) => {
      if (event.pointerType !== "mouse") return
      clearTimeout(closeTimer.current)
      closeTimer.current = setTimeout(
        () => setMode((current) => (current === "hover" ? "closed" : current)),
        HOVER_CLOSE_DELAY_MS,
      )
    },
  }

  return (
    <Popover
      open={mode !== "closed"}
      onOpenChange={(open) => setMode(open ? "pinned" : "closed")}
    >
      <PopoverTrigger
        type="button"
        aria-label={t("profile.shared_events_with", { name: person.name })}
        className={cn(
          layoutClass,
          "-m-2 w-[calc(100%+1rem)] rounded-lg p-2 transition-colors hover:bg-primary/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-primary/5",
        )}
        onClick={(event) => {
          // Replaces the default toggle, which would close a hover preview.
          event.preventDefault()
          setMode((current) => (current === "pinned" ? "closed" : "pinned"))
        }}
        {...hoverHandlers}
      >
        {content}
      </PopoverTrigger>
      <PopoverContent
        align="start"
        sideOffset={8}
        collisionPadding={16}
        hideWhenDetached
        aria-label={t("profile.shared_events_with", { name: person.name })}
        // Hovering must not move focus away from what the person is doing.
        onOpenAutoFocus={(event) => {
          if (mode !== "pinned") event.preventDefault()
        }}
        onCloseAutoFocus={(event) => {
          if (!wasPinned.current) event.preventDefault()
        }}
        className="portal-chrome flex max-h-[min(18rem,var(--radix-popover-content-available-height))] w-72 max-w-[calc(100vw-2rem)] flex-col rounded-xl p-3 text-left shadow-lg"
        {...hoverHandlers}
      >
        <p className="mb-2 text-sm font-semibold">
          {t("profile.shared_events_with", { name: person.name })}
        </p>
        <ul className="min-h-0 space-y-2 overflow-y-auto">
          {sharedEvents.map((event) => (
            <li
              key={`${event.event_id}:${event.start_time}`}
              className="border-t border-border/70 pt-2 first:border-0 first:pt-0"
            >
              <p className="break-words text-sm font-medium leading-snug">
                {event.title}
              </p>
              <p className="mt-0.5 text-xs text-muted-foreground">
                {new Intl.DateTimeFormat(i18n.language, {
                  dateStyle: "medium",
                  timeStyle: "short",
                  timeZone: event.timezone,
                }).format(new Date(event.start_time))}
              </p>
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  )
}

function PeopleList({
  title,
  people,
  countLabel,
  isOnlyList,
}: {
  title: string
  people: ProfileStatsPerson[]
  countLabel: (count: number) => string
  isOnlyList: boolean
}) {
  return (
    <section>
      <h2 className="text-lg font-semibold tracking-tight text-foreground sm:text-xl">
        {title}
      </h2>
      <ol
        className={cn(
          "mt-4 grid grid-cols-1 gap-x-6 gap-y-5",
          isOnlyList && "sm:grid-cols-2 lg:grid-cols-5",
        )}
      >
        {people.map((person, index) => (
          <li key={person.human_id} className="min-w-0">
            <Person
              person={person}
              avatarColor={AVATAR_COLORS[index % AVATAR_COLORS.length]}
              countLabel={countLabel(person.event_count)}
              stacked={isOnlyList}
            />
          </li>
        ))}
      </ol>
    </section>
  )
}

/**
 * The people this person keeps running into. Most have no calendar activity,
 * so a list with nobody in it is left out instead of announced as empty.
 */
const ProfilePeople = ({ stats }: { stats: HumanProfileStats | null }) => {
  const { t } = useTranslation()
  const shared = (stats?.most_shared_attendees ?? []).slice(0, 5)
  const hosted = (stats?.most_active_attendees_of_hosted_events ?? []).slice(
    0,
    5,
  )
  if (shared.length === 0 && hosted.length === 0) return null
  const isOnlyList = shared.length === 0 || hosted.length === 0

  return (
    <div className={cn("grid gap-10", !isOnlyList && "md:grid-cols-2")}>
      {shared.length > 0 && (
        <PeopleList
          title={t("profile.people_shared_most")}
          people={shared}
          countLabel={(count) => t("profile.shared_events_count", { count })}
          isOnlyList={isOnlyList}
        />
      )}
      {hosted.length > 0 && (
        <PeopleList
          title={t("profile.people_attending_hosted_events")}
          people={hosted}
          countLabel={(count) => t("profile.hosted_events_count", { count })}
          isOnlyList={isOnlyList}
        />
      )}
    </div>
  )
}

export default ProfilePeople
