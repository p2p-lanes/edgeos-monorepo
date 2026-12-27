"use client"

import {
  isSafeMediaUrl,
  type StudioPreviewEventInfo,
} from "@edgeos/shared-theme"
import { type ReactNode, useId } from "react"
import type { TenantPublic } from "@/client"
import { cn } from "@/lib/utils"

/** Sample gathering shown until the studio sends its own `eventInfo`. */
export const DEFAULT_EVENT_INFO = {
  name: "Edge Gathering 2027",
  tagline:
    "A four-week pop-up village for builders, researchers and artists shaping what comes next.",
  location: "Lisbon, Portugal",
  start_date: "2027-05-30",
  end_date: "2027-06-27",
} as const

export interface PreviewEventInfo {
  name: string
  tagline: string | null
  location: string | null
  dates: string | null
  imageUrl: string | null
  logoUrl: string | null
}

function parseDay(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value)
  if (!match) return null
  const date = new Date(
    Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])),
  )
  return Number.isNaN(date.getTime()) ? null : date
}

const DAY_FORMAT = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
})
const YEAR_FORMAT = new Intl.DateTimeFormat("en-US", {
  year: "numeric",
  timeZone: "UTC",
})

/** "May 30 – Jun 27, 2027"; raw strings pass through when not ISO dates. */
export function formatDateRange(
  start: string | null | undefined,
  end: string | null | undefined,
): string | null {
  const startDate = start ? parseDay(start) : null
  const endDate = end ? parseDay(end) : null
  if (startDate && endDate) {
    return `${DAY_FORMAT.format(startDate)} – ${DAY_FORMAT.format(endDate)}, ${YEAR_FORMAT.format(endDate)}`
  }
  if (startDate) {
    return `${DAY_FORMAT.format(startDate)}, ${YEAR_FORMAT.format(startDate)}`
  }
  return start || end || null
}

function safeUrl(url: string | null | undefined): string | null {
  return url && isSafeMediaUrl(url) ? url.trim() : null
}

/**
 * The studio's sample gathering, falling back to the sample defaults and the
 * tenant's own branding (name, cover image, logo).
 */
export function resolveEventInfo(
  info: StudioPreviewEventInfo | null | undefined,
  tenant: TenantPublic | null | undefined,
): PreviewEventInfo {
  const name =
    info?.name?.trim() ||
    (tenant?.name ? `${tenant.name} Gathering` : DEFAULT_EVENT_INFO.name)
  const tagline =
    info?.tagline !== undefined ? info.tagline : DEFAULT_EVENT_INFO.tagline
  const location =
    info?.location !== undefined ? info.location : DEFAULT_EVENT_INFO.location
  const hasOwnDates =
    info?.start_date !== undefined || info?.end_date !== undefined
  const dates = hasOwnDates
    ? formatDateRange(info?.start_date, info?.end_date)
    : formatDateRange(
        DEFAULT_EVENT_INFO.start_date,
        DEFAULT_EVENT_INFO.end_date,
      )
  return {
    name,
    tagline: tagline?.trim() || null,
    location: location?.trim() || null,
    dates,
    imageUrl: safeUrl(info?.image_url) ?? safeUrl(tenant?.image_url),
    logoUrl: safeUrl(info?.logo_url) ?? safeUrl(tenant?.logo_url),
  }
}

export function initialsOf(name: string): string {
  const parts = name.split(/\s+/).filter(Boolean)
  return (
    parts
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? "")
      .join("") || "E"
  )
}

/** Tenant / theme logo, or a monogram tile in the primary colour. */
export function PreviewLogo({
  url,
  name,
  className,
}: {
  url: string | null
  name: string
  className?: string
}) {
  if (url) {
    return (
      // Plain <img>: tenant media comes from arbitrary hosts that next/image
      // would have to allow-list.
      // biome-ignore lint/performance/noImgElement: arbitrary tenant media host
      <img
        src={url}
        alt={name}
        className={cn("shrink-0 object-contain", className)}
        decoding="async"
      />
    )
  }
  return (
    <span
      role="img"
      aria-label={name}
      className={cn(
        "flex shrink-0 items-center justify-center rounded-md bg-primary text-xs font-bold text-primary-foreground",
        className,
      )}
    >
      {initialsOf(name)}
    </span>
  )
}

/** Small label above a heading; honours `typography.uppercase_eyebrows`. */
export function Eyebrow({
  children,
  className,
}: {
  children: ReactNode
  className?: string
}) {
  return (
    <p
      data-edgeos-part="eyebrow"
      className={cn(
        "portal-eyebrow text-xs font-semibold text-primary",
        className,
      )}
    >
      {children}
    </p>
  )
}

export function PageHeading({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow: string
  title: string
  description?: string
  actions?: ReactNode
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0 space-y-1.5">
        <Eyebrow>{eyebrow}</Eyebrow>
        <h1
          data-edgeos-part="page-title"
          className="text-2xl font-semibold tracking-tight break-words text-heading @xl:text-3xl"
        >
          {title}
        </h1>
        {description && (
          <p className="max-w-2xl text-sm text-heading-secondary">
            {description}
          </p>
        )}
      </div>
      {actions && (
        <div className="flex max-w-full flex-wrap gap-2">{actions}</div>
      )}
    </div>
  )
}

export type StatusTone = "success" | "warning" | "info" | "neutral"

const TONE_CLASSES: Record<StatusTone, string> = {
  success: "border-success/25 bg-success-muted text-success",
  warning: "border-warning/25 bg-warning-muted text-warning",
  info: "border-info/25 bg-info-muted text-info",
  neutral: "border-border bg-muted text-muted-foreground",
}

/** Status pill painted with the theme's `--success` / `--warning` / `--info`. */
export function StatusPill({
  tone,
  children,
  className,
}: {
  tone: StatusTone
  children: ReactNode
  className?: string
}) {
  return (
    <span
      data-tone={tone}
      data-edgeos-part="badge"
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold",
        TONE_CLASSES[tone],
        className,
      )}
    >
      <span
        aria-hidden="true"
        className="size-1.5 shrink-0 rounded-full bg-current"
      />
      {children}
    </span>
  )
}

/** Vertical rhythm between page sections, driven by `shape.density`. */
export function Sections({
  children,
  className,
  screen,
}: {
  children: ReactNode
  className?: string
  /** Rendered as `data-screen`, so tests and Custom CSS can target a page. */
  screen?: string
}) {
  return (
    <div
      data-screen={screen}
      className={cn("flex flex-col", className)}
      style={{ gap: "var(--portal-section-gap, 1.5rem)" }}
    >
      {children}
    </div>
  )
}

/** Card body padding driven by `shape.density`. */
export const CARD_PAD = "p-[var(--portal-card-padding,1.5rem)]"
export const CARD_PAD_BODY =
  "px-[var(--portal-card-padding,1.5rem)] pb-[var(--portal-card-padding,1.5rem)] pt-0"

/** Label + control pair; the render prop receives the control's `id`. */
export function Field({
  label,
  className,
  children,
}: {
  label: string
  className?: string
  children: (id: string) => ReactNode
}) {
  const id = useId()
  return (
    <div className={cn("space-y-1.5", className)}>
      <label htmlFor={id} className="block text-sm font-medium">
        {label}
      </label>
      {children(id)}
    </div>
  )
}
