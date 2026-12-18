"use client"

import {
  hasVisibleSurfaceBackground,
  pickReadableForeground,
  type SurfaceBackground,
} from "@edgeos/shared-theme"
import { CalendarDays, MapPin } from "lucide-react"
import NextImage from "next/image"
import { type CSSProperties, createContext, useContext } from "react"
import { useTranslation } from "react-i18next"
import type { PopupPublic } from "@/client"
import { ThemeBackgroundLayer } from "@/components/ThemeBackgroundLayer"
import { ButtonAnimated } from "@/components/ui/button"
import { CardAnimation, CardContent } from "@/components/ui/card"
import { formatDateRange } from "@/helpers/dates"
import { useIntentHandlers } from "@/hooks/useIntentHandlers"
import { imageOptimization } from "@/lib/image-optimization"
import { cn } from "@/lib/utils"
import { useResolvedTheme } from "@/providers/themeProvider"
import { EventProgressBar, type EventStatus } from "./EventProgressBar"

const CTA_KEYS: Record<EventStatus, string> = {
  not_started: "cta.not_started",
  draft: "cta.draft",
  pending_fee: "cta.pending_fee",
  "in review": "cta.in_review",
  accepted: "cta.accepted",
  rejected: "",
  withdrawn: "",
}

interface EventCardContext {
  popup: PopupPublic
  status: EventStatus
  /** The secondary text lines sit on hero media and take its readable ink. */
  onMedia: boolean
}

const EventCardCtx = createContext<EventCardContext | null>(null)

function useEventCard() {
  const ctx = useContext(EventCardCtx)
  if (!ctx) throw new Error("EventCard.* must be used within <EventCard>")
  return ctx
}

const POPUP_DATE_FORMAT: Intl.DateTimeFormatOptions = {
  day: "numeric",
  month: "long",
  year: "numeric",
}

interface RootProps {
  popup: PopupPublic
  status?: EventStatus
  children: React.ReactNode
}

/** Only a hero photo or video makes the card's text sit on arbitrary
 *  pixels; solid, gradient and texture heroes keep the theme's text tokens. */
function isMediaHero(background?: SurfaceBackground | null): boolean {
  return background?.type === "media" && Boolean(background.media_url)
}

const MEDIA_TEXT =
  "text-[color:var(--event-card-ink)] [text-shadow:var(--event-card-ink-shadow)]"

function Root({ popup, status = "not_started", children }: RootProps) {
  // The theme's hero surface (`backgrounds.hero`) paints behind the card's
  // content; the layer renders nothing when the theme leaves it unset.
  const heroBackground = useResolvedTheme().backgrounds?.hero
  // Over hero media the theme's muted text tokens land on a busy photo, so
  // the tagline, location and dates take the ink that reads on the theme's
  // overlay color, over a scrim of that color behind the text block.
  const onMedia = isMediaHero(heroBackground)
  const scrimColor = heroBackground?.overlay_color || "#000000"
  const ink = pickReadableForeground(scrimColor)
  // Variables, not inline colors: the lines read them through utilities, so
  // Custom CSS on the card's parts (unlayered) still overrides them.
  const mediaVars = onMedia
    ? ({
        "--event-card-ink": ink,
        "--event-card-ink-shadow":
          ink === "#ffffff"
            ? "0 1px 2px rgb(0 0 0 / 0.65)"
            : "0 1px 2px rgb(255 255 255 / 0.65)",
      } as CSSProperties)
    : undefined
  return (
    <EventCardCtx.Provider value={{ popup, status, onMedia }}>
      <CardAnimation
        data-edgeos-part="event-card"
        anim="entry"
        duration={0.6}
        className="relative w-full overflow-hidden"
        style={mediaVars}
      >
        <ThemeBackgroundLayer background={heroBackground} />
        {onMedia && (
          <div
            aria-hidden="true"
            data-event-card-scrim=""
            className="pointer-events-none absolute inset-0"
            style={{
              backgroundImage: `linear-gradient(180deg, color-mix(in srgb, ${scrimColor} 62%, transparent) 0%, color-mix(in srgb, ${scrimColor} 35%, transparent) 55%, transparent 100%)`,
            }}
          />
        )}
        <div className="relative z-10 flex flex-col sm:flex-row">
          {children}
        </div>
      </CardAnimation>
    </EventCardCtx.Provider>
  )
}

function Image() {
  const { popup } = useEventCard()
  const theme = useResolvedTheme()
  const heroBackground = theme.backgrounds?.hero
  const heroImageFit = theme.layout?.hero_image_fit ?? "cover"
  // "hidden" drops the side panel so the content spans the card; the popup's
  // image_url stays untouched for the switcher and ticket cards.
  if (heroImageFit === "hidden") return null
  // When the theme supplies a hero backdrop and the gathering has no cover
  // image of its own, skip the letter placeholder so the hero art fills the
  // card cleanly instead of sitting behind a translucent "Q" band.
  if (!popup.image_url && hasVisibleSurfaceBackground(heroBackground)) {
    return null
  }
  return (
    <div
      data-edgeos-part="event-card-image"
      data-fit={heroImageFit}
      // The side image only has room from lg up; below that it never had a
      // height, so hide it outright instead of leaving an empty 0x0 box.
      className="relative hidden lg:inline-block lg:w-1/3"
    >
      {popup.image_url ? (
        heroImageFit === "contain" ? (
          <div className="absolute inset-4 flex items-center justify-center">
            {/* biome-ignore lint/performance/noImgElement: preserve intrinsic aspect ratio without NextImage fill stretching */}
            <img
              src={popup.image_url}
              alt={popup.name}
              className="h-auto w-auto max-h-full max-w-full object-contain"
              decoding="async"
            />
          </div>
        ) : (
          <NextImage
            src={popup.image_url}
            alt={popup.name}
            fill
            sizes="(max-width: 1024px) 100vw, 33vw"
            className="object-cover w-full h-full"
            {...imageOptimization(popup.image_url)}
          />
        )
      ) : (
        <div className="flex h-full w-full items-center justify-center bg-gradient-to-br from-muted to-primary/15">
          <span className="text-4xl font-bold text-muted-foreground">
            {popup.name?.charAt(0) ?? "?"}
          </span>
        </div>
      )}
    </div>
  )
}

function Content({ children }: { children: React.ReactNode }) {
  return (
    <CardContent className="flex min-w-0 flex-col w-full p-[var(--portal-card-padding)] mr-10">
      {children}
    </CardContent>
  )
}

function Title() {
  const { popup } = useEventCard()
  return (
    <h3
      data-edgeos-part="page-title"
      className="text-2xl font-bold mb-2 text-card-foreground break-words"
    >
      {popup.name}
    </h3>
  )
}

function Tagline() {
  const { popup, onMedia } = useEventCard()
  const tagline = popup.tagline?.trim()
  if (!tagline) return null
  return (
    <p
      className={cn(
        "text-sm text-heading-secondary mb-4 break-words",
        onMedia && MEDIA_TEXT,
      )}
    >
      {tagline}
    </p>
  )
}

function Location() {
  const { popup, onMedia } = useEventCard()
  const location = popup.location?.trim()
  // No location means no row: a lone pin icon reads as missing data.
  if (!location) return null
  return (
    <div
      className={cn(
        "flex min-w-0 items-center text-sm text-heading-secondary mb-2",
        onMedia && MEDIA_TEXT,
      )}
    >
      <MapPin className="mr-2 h-4 w-4 shrink-0" />
      <span className="min-w-0 break-words">{location}</span>
    </div>
  )
}

function DateRange() {
  const { popup, onMedia } = useEventCard()
  if (!popup.start_date && !popup.end_date) return null
  const range = formatDateRange(
    popup.start_date,
    popup.end_date,
    POPUP_DATE_FORMAT,
  )
  if (!range) return null

  return (
    <div
      className={cn(
        "flex min-w-0 items-center text-sm text-heading-secondary mb-4",
        onMedia && MEDIA_TEXT,
      )}
    >
      <CalendarDays className="mr-2 h-4 w-4 shrink-0" />
      <span className="min-w-0">{range}</span>
    </div>
  )
}

function Progress() {
  const { status } = useEventCard()
  return (
    <div className="my-6">
      <EventProgressBar status={status} />
    </div>
  )
}

interface ApplyButtonProps {
  onClick: () => void
  labelKey?: string
  /** Hover, focus or touch: the person is about to click. */
  onIntent?: () => void
}

function ApplyButton({ onClick, labelKey, onIntent }: ApplyButtonProps) {
  const { status } = useEventCard()
  const { t } = useTranslation()
  const intentHandlers = useIntentHandlers(onIntent)
  const key = labelKey ?? CTA_KEYS[status]
  if (!key) return null

  return (
    <div className="flex items-end justify-end sm:justify-end">
      <ButtonAnimated
        onClick={onClick}
        {...intentHandlers}
        className="w-full md:w-auto px-9"
      >
        {t(key)}
      </ButtonAnimated>
    </div>
  )
}

export const EventCard = Object.assign(Root, {
  Image,
  Content,
  Title,
  Tagline,
  Location,
  DateRange,
  Progress,
  ApplyButton,
})

export type { EventStatus } from "./EventProgressBar"
