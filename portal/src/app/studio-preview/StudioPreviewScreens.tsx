"use client"

import {
  hasVisibleSurfaceBackground,
  isSafeMediaUrl,
  type SurfaceBackground,
} from "@edgeos/shared-theme"
import {
  ArrowLeft,
  ArrowRight,
  CalendarDays,
  Check,
  CheckCircle,
  Clock,
  FileText,
  Hourglass,
  Mail,
  MapPin,
  Minus,
  Plus,
  Search,
  ShoppingBag,
  Sparkles,
  Ticket,
  Users,
} from "lucide-react"
import { type CSSProperties, useState } from "react"
import { interpolate } from "@/app/checkout/[popupSlug]/thank-you/orderData"
import { ThemeBackgroundLayer } from "@/components/ThemeBackgroundLayer"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { getRegistryIcon } from "@/lib/checkoutStepIcons"
import { readThankYouConfig } from "@/lib/thank-you-config"
import { cn } from "@/lib/utils"
import { useResolvedTheme } from "@/providers/themeProvider"
import type { PortalPreviewPage } from "./StudioPreviewChrome"
import {
  CARD_PAD,
  CARD_PAD_BODY,
  Eyebrow,
  Field,
  initialsOf,
  PageHeading,
  type PreviewEventInfo,
  PreviewLogo,
  Sections,
  StatusPill,
} from "./StudioPreviewParts"

const SAMPLE_FIRST_NAME = "Alex"

/** Cards in a grid may shrink with their track and never paint past it. */
const GRID_CARD = "min-w-0 overflow-hidden"

/** Title + status pill: the pill wraps under the title when space runs out. */
const CARD_HEADER_ROW = "flex flex-wrap items-center justify-between gap-2"

// ─── Home ───────────────────────────────────────────────────────────────────

export function HomeScreen({
  event,
  onNavigate,
}: {
  event: PreviewEventInfo
  onNavigate: (page: PortalPreviewPage) => void
}) {
  const theme = useResolvedTheme()
  const heroBackground = theme.backgrounds?.hero
  const heroImageFit = theme.layout?.hero_image_fit ?? "cover"
  const statusPill = (
    <StatusPill tone="success" className="bg-card/90">
      Happening soon
    </StatusPill>
  )

  return (
    <Sections screen="home">
      <PageHeading
        eyebrow="Welcome back"
        title={`Hi ${SAMPLE_FIRST_NAME}, here's your gathering`}
        description="Everything you need before you arrive, in one place."
      />

      <Card
        data-edgeos-part="event-card"
        className="relative min-w-0 overflow-hidden p-0"
      >
        {heroImageFit !== "hidden" && (
          <div
            data-edgeos-part="event-card-image"
            data-fit={heroImageFit}
            className="relative h-44 w-full overflow-hidden bg-muted @xl:h-56"
          >
            {event.imageUrl ? (
              heroImageFit === "contain" ? (
                <div className="flex size-full items-center justify-center p-4">
                  {/* biome-ignore lint/performance/noImgElement: arbitrary tenant media host */}
                  <img
                    src={event.imageUrl}
                    alt=""
                    className="h-auto w-auto max-h-full max-w-full object-contain"
                    decoding="async"
                  />
                </div>
              ) : (
                // biome-ignore lint/performance/noImgElement: arbitrary tenant media host
                <img
                  src={event.imageUrl}
                  alt=""
                  className="size-full object-cover"
                  decoding="async"
                />
              )
            ) : hasVisibleSurfaceBackground(heroBackground) ? (
              <ThemeBackgroundLayer background={heroBackground} />
            ) : (
              <div
                aria-hidden="true"
                className="size-full"
                style={{
                  backgroundImage:
                    "linear-gradient(135deg, var(--primary) 0%, color-mix(in oklab, var(--primary) 45%, var(--accent)) 60%, var(--accent) 100%)",
                }}
              />
            )}
            <div className="absolute top-4 right-4 left-4">{statusPill}</div>
          </div>
        )}
        <div className={cn("space-y-3", CARD_PAD)}>
          {heroImageFit === "hidden" && <div>{statusPill}</div>}
          <div className="space-y-1">
            <Eyebrow>Your gathering</Eyebrow>
            <h2
              data-edgeos-part="page-title"
              className="text-xl font-semibold tracking-tight break-words text-heading @xl:text-2xl"
            >
              {event.name}
            </h2>
            {event.tagline && (
              <p className="text-sm break-words text-muted-foreground">
                {event.tagline}
              </p>
            )}
          </div>
          {(event.location || event.dates) && (
            <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm text-muted-foreground">
              {event.location && (
                <span className="inline-flex min-w-0 items-center gap-1.5">
                  <MapPin className="size-4 shrink-0" aria-hidden="true" />
                  <span className="min-w-0 break-words">{event.location}</span>
                </span>
              )}
              {event.dates && (
                <span className="inline-flex min-w-0 items-center gap-1.5">
                  <CalendarDays
                    className="size-4 shrink-0"
                    aria-hidden="true"
                  />
                  {event.dates}
                </span>
              )}
            </div>
          )}
        </div>
      </Card>

      <div className="grid grid-cols-1 gap-[var(--portal-section-gap,1.5rem)] @xl:grid-cols-2 @3xl:grid-cols-3">
        <Card className={GRID_CARD}>
          <CardHeader className={CARD_PAD}>
            <div className={CARD_HEADER_ROW}>
              <CardTitle>Application</CardTitle>
              <StatusPill tone="success">Accepted</StatusPill>
            </div>
            <CardDescription>
              Your spot is confirmed. Next, pick your pass.
            </CardDescription>
          </CardHeader>
          <CardFooter className={cn(CARD_PAD_BODY, "flex-wrap gap-2")}>
            <Button
              size="sm"
              className="max-w-full"
              onClick={() => onNavigate("passes")}
            >
              Get your pass
              <ArrowRight aria-hidden="true" />
            </Button>
            <Button
              size="sm"
              variant="outline"
              className="max-w-full"
              onClick={() => onNavigate("application")}
            >
              View
            </Button>
          </CardFooter>
        </Card>
        <Card className={GRID_CARD}>
          <CardHeader className={CARD_PAD}>
            <div className={CARD_HEADER_ROW}>
              <CardTitle>Passes</CardTitle>
              <StatusPill tone="warning">Early bird</StatusPill>
            </div>
            <CardDescription>
              Early-bird pricing ends in 3 days.
            </CardDescription>
          </CardHeader>
          <CardContent className={CARD_PAD_BODY}>
            <p className="text-2xl font-semibold break-words text-heading">
              $1,450
              <span className="ml-1 text-sm font-normal text-muted-foreground">
                / month
              </span>
            </p>
          </CardContent>
        </Card>
        <Card className={GRID_CARD}>
          <CardHeader className={CARD_PAD}>
            <div className={CARD_HEADER_ROW}>
              <CardTitle>Community</CardTitle>
              <StatusPill tone="info">312 going</StatusPill>
            </div>
            <CardDescription>Meet residents before you arrive.</CardDescription>
          </CardHeader>
          <CardFooter className={cn(CARD_PAD_BODY, "flex-wrap")}>
            <Button
              size="sm"
              variant="secondary"
              className="max-w-full"
              onClick={() => onNavigate("directory")}
            >
              Open directory
            </Button>
          </CardFooter>
        </Card>
      </div>

      <Card className={GRID_CARD}>
        <CardHeader className={CARD_PAD}>
          <Eyebrow>Coming up</Eyebrow>
          <CardTitle className="text-lg">Upcoming highlights</CardTitle>
        </CardHeader>
        <CardContent className={cn(CARD_PAD_BODY, "space-y-3")}>
          {HIGHLIGHTS.map((item) => (
            <div
              key={item.title}
              className="flex min-w-0 items-center gap-3 rounded-[var(--radius)] border bg-background/60 p-3 @md:gap-4"
            >
              <div className="flex size-12 shrink-0 flex-col items-center justify-center rounded-md bg-primary/10 text-primary">
                <span className="text-[10px] font-semibold uppercase">
                  {item.month}
                </span>
                <span className="text-lg leading-none font-bold">
                  {item.day}
                </span>
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium text-heading">
                  {item.title}
                </p>
                <p className="truncate text-sm text-muted-foreground">
                  {item.detail}
                </p>
              </div>
              <Badge variant="outline" className="shrink-0">
                {item.track}
              </Badge>
            </div>
          ))}
        </CardContent>
        <CardFooter className={CARD_PAD_BODY}>
          <Button
            variant="link"
            className="px-0"
            onClick={() => onNavigate("events")}
          >
            See the full schedule
            <ArrowRight aria-hidden="true" />
          </Button>
        </CardFooter>
      </Card>
    </Sections>
  )
}

const HIGHLIGHTS = [
  {
    month: "May",
    day: "30",
    title: "Opening ceremony",
    detail: "Main plaza · 6:00 PM",
    track: "Community",
  },
  {
    month: "Jun",
    day: "02",
    title: "Longevity research salon",
    detail: "Library · 4:30 PM",
    track: "Science",
  },
  {
    month: "Jun",
    day: "05",
    title: "Builders demo night",
    detail: "Workshop hall · 7:00 PM",
    track: "Tech",
  },
] as const

// ─── Login ──────────────────────────────────────────────────────────────────

function LoginForm({
  logoUrl,
  name,
  layout,
}: {
  logoUrl: string | null
  name: string
  layout: "split" | "centered" | "minimal"
}) {
  const branding = useResolvedTheme().branding
  const headline = branding?.login_headline?.trim() || `Welcome to ${name}`
  const subtitle =
    branding?.login_subtitle?.trim() ||
    "Enter your email and we'll send you a one-time login code."

  return (
    <div
      data-edgeos-part={layout === "centered" ? undefined : "login-card"}
      className={cn(
        "mx-auto w-full max-w-md space-y-8",
        layout === "centered" && "p-8",
      )}
    >
      <PreviewLogo
        url={logoUrl}
        name={name}
        className={cn(
          "mx-auto",
          logoUrl ? "h-24 w-full max-w-[200px]" : "size-16 text-lg",
        )}
      />
      <div className="space-y-2 text-center">
        <h1
          data-edgeos-part="page-title"
          className="text-2xl font-semibold tracking-tight break-words text-heading sm:text-3xl"
        >
          {headline}
        </h1>
        <p className="text-sm break-words text-heading-secondary">{subtitle}</p>
      </div>
      <form
        className="space-y-4"
        onSubmit={(formEvent) => formEvent.preventDefault()}
      >
        <Field label="Email">
          {(id) => (
            <Input
              id={id}
              type="email"
              placeholder="you@example.com"
              defaultValue="alex@example.com"
              autoComplete="off"
            />
          )}
        </Field>
        <Button type="submit" className="h-10 w-full">
          <Mail aria-hidden="true" />
          Continue
        </Button>
        <p className="text-center text-xs text-muted-foreground">
          By continuing you agree to the gathering's terms and privacy policy.
        </p>
      </form>
    </div>
  )
}

export function LoginScreen({ event }: { event: PreviewEventInfo }) {
  const theme = useResolvedTheme()
  const layout = theme.layout?.login_layout ?? "split"
  const loginBackground = theme.backgrounds?.login
  // Already the theme's light/dark logo when set, else the tenant's.
  const logoUrl = event.logoUrl

  if (layout === "centered") {
    const backdrop: SurfaceBackground | undefined = hasVisibleSurfaceBackground(
      loginBackground,
    )
      ? loginBackground
      : event.imageUrl
        ? {
            type: "media",
            media_type: "image",
            media_url: event.imageUrl,
            overlay_color: "#000000",
            overlay_opacity: 25,
          }
        : undefined
    return (
      <div
        data-screen="login"
        data-login-layout="centered"
        data-edgeos-part="login-page"
        className="relative flex min-h-svh items-center justify-center overflow-hidden bg-muted px-4 py-10"
      >
        <ThemeBackgroundLayer background={backdrop} />
        <div
          data-edgeos-part="login-card"
          className="portal-theme-card relative w-full max-w-md rounded-[calc(var(--radius)+0.5rem)] border bg-card text-card-foreground shadow-xl"
        >
          <LoginForm logoUrl={logoUrl} name={event.name} layout="centered" />
        </div>
      </div>
    )
  }

  if (layout === "minimal") {
    return (
      <div
        data-screen="login"
        data-login-layout="minimal"
        data-edgeos-part="login-page"
        className="relative flex min-h-svh items-center justify-center overflow-hidden bg-background px-4"
      >
        <ThemeBackgroundLayer background={loginBackground} />
        <div className="relative w-full">
          <LoginForm logoUrl={logoUrl} name={event.name} layout="minimal" />
        </div>
      </div>
    )
  }

  const hasThemeBackground = hasVisibleSurfaceBackground(loginBackground)
  return (
    <div
      data-screen="login"
      data-login-layout="split"
      data-edgeos-part="login-page"
      className="flex min-h-svh"
    >
      <div className="relative hidden items-end overflow-hidden bg-muted p-8 md:flex md:w-1/2">
        {hasThemeBackground ? (
          <ThemeBackgroundLayer background={loginBackground} />
        ) : event.imageUrl ? (
          // biome-ignore lint/performance/noImgElement: arbitrary tenant media host
          <img
            src={event.imageUrl}
            alt=""
            className="absolute inset-0 size-full object-cover"
            decoding="async"
          />
        ) : (
          <div
            aria-hidden="true"
            className="absolute inset-0"
            style={{
              backgroundImage:
                "linear-gradient(160deg, var(--primary) 0%, color-mix(in oklab, var(--primary) 40%, var(--background)) 100%)",
            }}
          />
        )}
        <div className="relative rounded-[var(--radius)] bg-background/80 p-4 backdrop-blur">
          <p className="text-sm font-semibold text-heading">{event.name}</p>
          {event.dates && (
            <p className="text-xs text-muted-foreground">{event.dates}</p>
          )}
        </div>
      </div>
      <div className="flex w-full min-w-0 items-center justify-center bg-background px-6 py-10 md:w-1/2">
        <LoginForm logoUrl={logoUrl} name={event.name} layout="split" />
      </div>
    </div>
  )
}

// ─── Application ────────────────────────────────────────────────────────────

const APPLICATION_STEPS = ["Personal", "Participation", "Review"] as const
const ROLES = ["Builder", "Researcher", "Artist", "Organizer"] as const

export function ApplicationScreen({ event }: { event: PreviewEventInfo }) {
  const [role, setRole] = useState<(typeof ROLES)[number]>("Builder")

  return (
    <Sections screen="application">
      <PageHeading
        eyebrow="Application"
        title={`Apply to ${event.name}`}
        description="Tell us a bit about yourself. You can save a draft and come back anytime."
        actions={<StatusPill tone="info">Draft saved 2 min ago</StatusPill>}
      />

      <ol className="grid grid-cols-3 gap-2" aria-label="Application progress">
        {APPLICATION_STEPS.map((step, index) => {
          const state =
            index === 0 ? "done" : index === 1 ? "current" : "upcoming"
          return (
            <li key={step} className="min-w-0 space-y-2">
              <div
                className={cn(
                  "h-1.5 rounded-full",
                  state === "upcoming" ? "bg-muted" : "bg-primary",
                  state === "current" && "bg-primary/60",
                )}
              />
              <p
                className={cn(
                  "flex min-w-0 items-center gap-1.5 text-xs font-medium",
                  state === "upcoming"
                    ? "text-muted-foreground"
                    : "text-foreground",
                )}
                aria-current={state === "current" ? "step" : undefined}
              >
                {state === "done" && (
                  <Check className="size-3.5 text-success" aria-hidden="true" />
                )}
                {index + 1}. {step}
              </p>
            </li>
          )
        })}
      </ol>

      <Card className={GRID_CARD}>
        <CardHeader className={CARD_PAD}>
          <div className={CARD_HEADER_ROW}>
            <CardTitle className="text-lg">Personal details</CardTitle>
            <StatusPill tone="success">All required fields complete</StatusPill>
          </div>
          <CardDescription>
            Shared with the organizers only, never with other attendees.
          </CardDescription>
        </CardHeader>
        <CardContent
          className={cn(CARD_PAD_BODY, "grid gap-4 @lg:grid-cols-2")}
        >
          <Field label="First name">
            {(id) => <Input id={id} defaultValue={SAMPLE_FIRST_NAME} />}
          </Field>
          <Field label="Last name">
            {(id) => <Input id={id} defaultValue="Rivera" />}
          </Field>
          <Field label="Email">
            {(id) => (
              <Input id={id} type="email" defaultValue="alex@example.com" />
            )}
          </Field>
          <Field label="Organization">
            {(id) => <Input id={id} placeholder="Where do you work?" />}
          </Field>
          <fieldset className="min-w-0 space-y-2 @lg:col-span-2">
            <legend className="text-sm font-medium">
              How will you participate?
            </legend>
            <div className="flex flex-wrap gap-2">
              {ROLES.map((option) => (
                <button
                  key={option}
                  type="button"
                  aria-pressed={role === option}
                  onClick={() => setRole(option)}
                  className={cn(
                    "rounded-full border px-3 py-1 text-sm transition-colors",
                    role === option
                      ? "border-primary bg-primary text-primary-foreground"
                      : "border-input bg-background hover:bg-accent hover:text-accent-foreground",
                  )}
                >
                  {option}
                </button>
              ))}
            </div>
          </fieldset>
          <Field
            label="What would you like to work on during the gathering?"
            className="@lg:col-span-2"
          >
            {(id) => (
              <Textarea
                id={id}
                rows={4}
                defaultValue="I'm prototyping open-source tools for community governance and would love to run a weekly workshop."
              />
            )}
          </Field>
        </CardContent>
        <CardFooter
          className={cn(CARD_PAD_BODY, "flex-wrap justify-end gap-2")}
        >
          <Button variant="secondary" className="max-w-full">
            Save draft
          </Button>
          <Button className="max-w-full">
            Submit application
            <ArrowRight aria-hidden="true" />
          </Button>
        </CardFooter>
      </Card>
    </Sections>
  )
}

// ─── Passes ─────────────────────────────────────────────────────────────────

const AVAILABLE_PASSES = [
  {
    title: "Full month",
    description: "All four weeks, every session and shared workspace.",
    price: 1450,
    status: { tone: "warning", label: "Early bird ending" },
  },
  {
    title: "Two weeks",
    description: "Pick any two consecutive weeks.",
    price: 850,
    status: { tone: "success", label: "Available" },
  },
  {
    title: "Resident week",
    description: "One week with on-site housing included.",
    price: 620,
    status: { tone: "info", label: "Resident" },
  },
] as const

function formatPrice(value: number): string {
  return `$${value.toLocaleString("en-US")}`
}

export function PassesScreen({ event }: { event: PreviewEventInfo }) {
  const [quantity, setQuantity] = useState(1)
  const unitPrice = AVAILABLE_PASSES[0].price

  return (
    <Sections screen="passes">
      <PageHeading
        eyebrow="Passes"
        title="Your passes"
        description={`Manage passes for you and your group at ${event.name}.`}
      />

      <Card className={GRID_CARD}>
        <CardHeader className={CARD_PAD}>
          <CardTitle className="text-lg">Your passes</CardTitle>
          <CardDescription>Show the QR code at check-in.</CardDescription>
        </CardHeader>
        <CardContent
          className={cn(CARD_PAD_BODY, "grid gap-3 @2xl:grid-cols-2")}
        >
          {[
            { holder: "Alex Rivera", pass: "Two weeks · Jun 1 – Jun 14" },
            { holder: "Sam Rivera", pass: "Kids pass · Jun 1 – Jun 14" },
          ].map((item) => (
            <div
              key={item.holder}
              className="flex min-w-0 items-center gap-3 rounded-[var(--radius)] border bg-background/60 p-3"
            >
              <span className="flex size-10 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                <Ticket className="size-5" aria-hidden="true" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium text-heading">
                  {item.holder}
                </p>
                <p className="truncate text-xs text-muted-foreground">
                  {item.pass}
                </p>
              </div>
              <StatusPill tone="success">Active</StatusPill>
            </div>
          ))}
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 gap-[var(--portal-section-gap,1.5rem)] @4xl:grid-cols-[minmax(0,1fr)_20rem]">
        <Card className={GRID_CARD}>
          <CardHeader className={CARD_PAD}>
            <CardTitle className="text-lg">Available tickets</CardTitle>
            <CardDescription>Prices include all venue fees.</CardDescription>
          </CardHeader>
          <CardContent className={cn(CARD_PAD_BODY, "space-y-3")}>
            {AVAILABLE_PASSES.map((pass, index) => (
              <div
                key={pass.title}
                className={cn(
                  "flex min-w-0 flex-wrap items-center gap-x-4 gap-y-3 rounded-[var(--radius)] border p-4",
                  index === 0 && "border-primary ring-1 ring-primary/30",
                )}
              >
                <div className="min-w-0 flex-1 basis-48 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="font-medium text-heading">{pass.title}</p>
                    <StatusPill tone={pass.status.tone}>
                      {pass.status.label}
                    </StatusPill>
                  </div>
                  <p className="text-sm text-muted-foreground">
                    {pass.description}
                  </p>
                </div>
                <p className="text-lg font-semibold text-heading">
                  {formatPrice(pass.price)}
                </p>
                {index === 0 && (
                  <fieldset
                    className="m-0 flex items-center rounded-md border p-0"
                    aria-label="Quantity"
                  >
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label="Decrease quantity"
                      onClick={() => setQuantity((q) => Math.max(1, q - 1))}
                    >
                      <Minus aria-hidden="true" />
                    </Button>
                    <span className="w-8 text-center text-sm font-medium tabular-nums">
                      {quantity}
                    </span>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label="Increase quantity"
                      onClick={() => setQuantity((q) => Math.min(9, q + 1))}
                    >
                      <Plus aria-hidden="true" />
                    </Button>
                  </fieldset>
                )}
              </div>
            ))}
          </CardContent>
        </Card>

        <Card className={cn(GRID_CARD, "h-fit")}>
          <CardHeader className={CARD_PAD}>
            <CardTitle className="text-lg">Order summary</CardTitle>
          </CardHeader>
          <CardContent className={cn(CARD_PAD_BODY, "space-y-2 text-sm")}>
            <div className="flex justify-between gap-3">
              <span className="text-muted-foreground">
                Full month × {quantity}
              </span>
              <span>{formatPrice(unitPrice * quantity)}</span>
            </div>
            <div className="flex justify-between gap-3">
              <span className="text-muted-foreground">Early-bird discount</span>
              <span className="text-success">
                −{formatPrice(150 * quantity)}
              </span>
            </div>
            <div className="flex justify-between gap-3 border-t pt-2 font-semibold text-heading">
              <span>Total</span>
              <span>{formatPrice((unitPrice - 150) * quantity)}</span>
            </div>
          </CardContent>
          <CardFooter className={CARD_PAD_BODY}>
            <Button className="w-full">
              <ShoppingBag aria-hidden="true" />
              Buy pass
            </Button>
          </CardFooter>
        </Card>
      </div>
    </Sections>
  )
}

// ─── Events ─────────────────────────────────────────────────────────────────

const EVENT_DAYS = ["Mon 1", "Tue 2", "Wed 3", "Thu 4", "Fri 5"] as const

const SCHEDULE = [
  {
    time: "9:00 – 10:30 AM",
    title: "Morning systems check-in",
    venue: "Main plaza",
    host: "Priya Shah",
    track: "Community",
    capacity: { tone: "success", label: "18 spots left" },
    going: true,
  },
  {
    time: "2:00 – 3:30 PM",
    title: "Open protocols workshop",
    venue: "Workshop hall",
    host: "Mateo Alvarez",
    track: "Tech",
    capacity: { tone: "warning", label: "Almost full" },
    going: false,
  },
  {
    time: "7:00 – 9:00 PM",
    title: "Community dinner & lightning talks",
    venue: "Garden terrace",
    host: "Organizing team",
    track: "Social",
    capacity: { tone: "info", label: "Open to all" },
    going: false,
  },
] as const

export function EventsScreen({ event }: { event: PreviewEventInfo }) {
  const [day, setDay] = useState<string>(EVENT_DAYS[0])

  return (
    <Sections screen="events">
      <PageHeading
        eyebrow="Schedule"
        title="Gathering schedule"
        description={`Sessions, workshops and socials at ${event.name}.`}
        actions={
          <Button variant="outline" size="sm">
            <CalendarDays aria-hidden="true" />
            Add to calendar
          </Button>
        }
      />

      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Day">
        {EVENT_DAYS.map((option) => (
          <button
            key={option}
            type="button"
            role="tab"
            aria-selected={day === option}
            onClick={() => setDay(option)}
            className={cn(
              "rounded-full border px-3.5 py-1.5 text-sm font-medium transition-colors",
              day === option
                ? "border-primary bg-primary text-primary-foreground"
                : "border-input bg-background text-foreground hover:bg-accent",
            )}
          >
            {option}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-[var(--portal-section-gap,1.5rem)] @xl:grid-cols-2 @4xl:grid-cols-3">
        {SCHEDULE.map((session) => (
          <Card key={session.title} className={cn(GRID_CARD, "flex flex-col")}>
            <CardHeader className={cn(CARD_PAD, "space-y-3")}>
              <div className={CARD_HEADER_ROW}>
                <Badge variant="secondary">{session.track}</Badge>
                <StatusPill tone={session.capacity.tone}>
                  {session.capacity.label}
                </StatusPill>
              </div>
              <CardTitle className="text-base leading-snug">
                {session.title}
              </CardTitle>
            </CardHeader>
            <CardContent
              className={cn(CARD_PAD_BODY, "flex-1 space-y-1.5 text-sm")}
            >
              <p className="flex min-w-0 items-center gap-2 text-muted-foreground">
                <Clock className="size-4 shrink-0" aria-hidden="true" />
                {session.time}
              </p>
              <p className="flex min-w-0 items-center gap-2 text-muted-foreground">
                <MapPin className="size-4 shrink-0" aria-hidden="true" />
                {session.venue}
              </p>
              <p className="flex min-w-0 items-center gap-2 text-muted-foreground">
                <Users className="size-4 shrink-0" aria-hidden="true" />
                Hosted by {session.host}
              </p>
            </CardContent>
            <CardFooter className={cn(CARD_PAD_BODY, "flex-wrap gap-2")}>
              {session.going ? (
                <Button size="sm" variant="outline">
                  <Check aria-hidden="true" />
                  Going
                </Button>
              ) : (
                <Button size="sm">RSVP</Button>
              )}
              <Button size="sm" variant="ghost">
                Details
              </Button>
            </CardFooter>
          </Card>
        ))}
      </div>
    </Sections>
  )
}

// ─── Directory ──────────────────────────────────────────────────────────────

const ATTENDEES = [
  {
    name: "Priya Shah",
    role: "Climate researcher",
    bio: "Modelling urban heat islands and cooling interventions.",
    tags: ["Science", "Climate"],
  },
  {
    name: "Mateo Alvarez",
    role: "Protocol engineer",
    bio: "Building open infrastructure for local currencies.",
    tags: ["Tech", "Crypto"],
  },
  {
    name: "Hana Kobayashi",
    role: "Artist in residence",
    bio: "Large-format murals and generative light installations.",
    tags: ["Art"],
  },
  {
    name: "Jonas Weber",
    role: "Founder",
    bio: "Prefab housing for fast-growing small towns.",
    tags: ["Housing", "Startups"],
  },
  {
    name: "Amara Okafor",
    role: "Physician",
    bio: "Preventive health and longevity clinics.",
    tags: ["Health"],
  },
  {
    name: "Lucía Romero",
    role: "Community organizer",
    bio: "Running the gathering's kids' program.",
    tags: ["Community", "Education"],
  },
] as const

const DIRECTORY_FILTERS = ["All", "Science", "Tech", "Art", "Health"] as const

export function DirectoryScreen() {
  const [filter, setFilter] = useState<string>("All")
  const [query, setQuery] = useState("")
  const visible = ATTENDEES.filter(
    (person) =>
      (filter === "All" || person.tags.some((tag) => tag === filter)) &&
      (!query ||
        `${person.name} ${person.role}`
          .toLowerCase()
          .includes(query.toLowerCase())),
  )

  return (
    <Sections screen="directory">
      <PageHeading
        eyebrow="Directory"
        title="Attendee directory"
        description="Find people with shared interests before you arrive."
      />

      <div className="flex flex-col gap-3 @2xl:flex-row @2xl:items-center">
        <div className="relative min-w-0 @2xl:max-w-sm @2xl:flex-1">
          <Search
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <Input
            aria-label="Search attendees"
            placeholder="Search by name or role"
            className="pl-9"
            value={query}
            onChange={(changeEvent) => setQuery(changeEvent.target.value)}
          />
        </div>
        <div className="flex flex-wrap gap-2">
          {DIRECTORY_FILTERS.map((option) => (
            <button
              key={option}
              type="button"
              aria-pressed={filter === option}
              onClick={() => setFilter(option)}
              className={cn(
                "rounded-full border px-3 py-1 text-xs font-medium transition-colors",
                filter === option
                  ? "border-primary bg-primary/10 text-primary"
                  : "border-input bg-background text-muted-foreground hover:bg-accent",
              )}
            >
              {option}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-[var(--portal-section-gap,1.5rem)] @lg:grid-cols-2 @3xl:grid-cols-3">
        {visible.map((person) => (
          <Card key={person.name} className={GRID_CARD}>
            <CardContent className={cn(CARD_PAD, "space-y-3")}>
              <div className="flex min-w-0 items-center gap-3">
                <span className="flex size-11 shrink-0 items-center justify-center rounded-full bg-primary text-sm font-semibold text-primary-foreground">
                  {initialsOf(person.name)}
                </span>
                <div className="min-w-0">
                  <p className="truncate font-medium text-heading">
                    {person.name}
                  </p>
                  <p className="truncate text-xs text-muted-foreground">
                    {person.role}
                  </p>
                </div>
              </div>
              <p className="text-sm text-muted-foreground">{person.bio}</p>
              <div className="flex flex-wrap gap-1.5">
                {person.tags.map((tag) => (
                  <Badge key={tag} variant="outline">
                    {tag}
                  </Badge>
                ))}
              </div>
            </CardContent>
          </Card>
        ))}
        {visible.length === 0 && (
          <p className="text-sm text-muted-foreground">
            No attendees match these filters.
          </p>
        )}
      </div>
    </Sections>
  )
}

// ─── Checkout ───────────────────────────────────────────────────────────────

const CHECKOUT_TICKETS = [
  { title: "Full month", detail: "May 30 – Jun 27", price: 1450, qty: 1 },
  {
    title: "Two weeks",
    detail: "Any two consecutive weeks",
    price: 850,
    qty: 0,
  },
  { title: "Day pass", detail: "Single day, any day", price: 95, qty: 2 },
] as const

const CHECKOUT_STEPS = ["Tickets", "Housing", "Your info", "Payment"] as const

export function CheckoutScreen({ event }: { event: PreviewEventInfo }) {
  const theme = useResolvedTheme()
  const shell = theme.checkout_shell === "stepper" ? "stepper" : "scrolly"
  const checkoutBackground = theme.backgrounds?.checkout
  const total = CHECKOUT_TICKETS.reduce(
    (sum, ticket) => sum + ticket.price * ticket.qty,
    0,
  )
  const count = CHECKOUT_TICKETS.reduce((sum, ticket) => sum + ticket.qty, 0)

  return (
    <div
      data-screen="checkout"
      data-edgeos-part="checkout-page"
      data-checkout-shell={shell}
      className="relative flex min-h-svh flex-col overflow-hidden bg-background"
    >
      <ThemeBackgroundLayer background={checkoutBackground} />

      <nav
        aria-label="Checkout steps"
        className="relative z-10 flex h-14 items-center gap-3 border-b bg-checkout-navbar-bg px-4 text-checkout-nav-text backdrop-blur sm:px-6"
      >
        <PreviewLogo url={event.logoUrl} name={event.name} className="size-7" />
        <span className="min-w-0 truncate text-sm font-semibold">
          {event.name}
        </span>
        <ol className="ml-auto hidden shrink-0 items-center gap-1 text-xs font-medium md:flex">
          {CHECKOUT_STEPS.map((step, index) => (
            <li
              key={step}
              data-edgeos-part="checkout-step-pill"
              aria-current={index === 0 ? "step" : undefined}
              className={cn(
                "rounded-full px-3 py-1",
                index === 0
                  ? "bg-checkout-nav-text text-checkout-navbar-bg"
                  : "opacity-70",
              )}
            >
              {step}
            </li>
          ))}
        </ol>
      </nav>

      <div className="relative z-10 mx-auto w-full max-w-3xl flex-1 px-4 pt-10 pb-32 sm:px-6">
        <p
          aria-hidden="true"
          data-edgeos-part="checkout-watermark"
          className="pointer-events-none absolute top-2 right-4 text-7xl font-black tracking-tighter text-checkout-watermark select-none sm:text-8xl"
        >
          01
        </p>
        <div data-edgeos-part="checkout-step" className="relative space-y-1.5">
          <span className="inline-flex items-center gap-1.5 rounded-full border bg-card/80 px-2.5 py-0.5 text-xs font-medium text-muted-foreground">
            <Sparkles className="size-3" aria-hidden="true" />
            {shell === "stepper" ? "Stepper layout" : "Scrolly layout"}
          </span>
          <div data-edgeos-part="checkout-step-header" className="space-y-1.5">
            <h1 className="text-3xl font-semibold tracking-tight break-words text-checkout-title sm:text-4xl">
              Choose your tickets
            </h1>
            <p className="text-sm text-checkout-subtitle">
              Select passes for everyone in your group. You can add housing
              next.
            </p>
          </div>
        </div>

        <div className="relative mt-8 space-y-3">
          {CHECKOUT_TICKETS.map((ticket) => (
            <div
              key={ticket.title}
              data-edgeos-part="checkout-card"
              className={cn(
                "portal-theme-card flex min-w-0 items-center gap-3 rounded-[var(--border-radius)] border bg-checkout-card-bg p-4 text-card-foreground shadow-sm sm:gap-4",
                ticket.qty > 0 && "ring-2 ring-primary/40",
              )}
            >
              <span className="flex size-10 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                <Ticket className="size-5" aria-hidden="true" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="font-medium">{ticket.title}</p>
                <p className="text-xs text-muted-foreground">{ticket.detail}</p>
              </div>
              <p className="shrink-0 font-semibold">
                {formatPrice(ticket.price)}
              </p>
              <span className="flex w-14 shrink-0 items-center justify-center rounded-md border py-1 text-sm tabular-nums">
                × {ticket.qty}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div className="fixed inset-x-0 bottom-0 z-20 px-4 pb-4 sm:px-6">
        <div className="mx-auto flex max-w-3xl items-center gap-3 rounded-[calc(var(--radius)+0.5rem)] bg-checkout-bottom-bar-bg px-4 py-3 text-checkout-bottom-bar-text shadow-xl sm:gap-4 sm:px-5">
          <button
            type="button"
            data-edgeos-part="checkout-back"
            className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-md px-2 text-sm font-medium opacity-70 transition-opacity hover:opacity-100"
          >
            <ArrowLeft className="size-4" aria-hidden="true" />
            Back
          </button>
          <div className="min-w-0 flex-1">
            <p className="text-xs opacity-80">
              {count} {count === 1 ? "ticket" : "tickets"}
            </p>
            <p className="text-lg font-semibold">{formatPrice(total)}</p>
          </div>
          <button
            type="button"
            data-edgeos-part="checkout-cta"
            className="inline-flex h-10 shrink-0 items-center gap-2 whitespace-nowrap rounded-md bg-checkout-button px-4 text-sm font-semibold text-checkout-button-title sm:px-5"
          >
            Continue
            <ArrowRight className="size-4" aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>
  )
}

// ─── Thank you ──────────────────────────────────────────────────────────────

/** Same reader and defaults as the real thank-you page
 *  (`FlowThankYouContent`), so the flat v2 fields and the nested runtime shape
 *  preview exactly as attendees will see them: the order summary only when
 *  the theme turns it on, the CTA and icon unless it turns them off. */
function readThankYou(theme: ReturnType<typeof useResolvedTheme>) {
  const config = readThankYouConfig(theme.thank_you)
  return {
    ...config,
    ctaShow: config.ctaShow ?? true,
    iconShow: config.iconShow ?? true,
    showOrderSummary: config.showOrderSummary ?? false,
  }
}

export function ThankYouScreen({ event }: { event: PreviewEventInfo }) {
  const theme = useResolvedTheme()
  const thankYou = readThankYou(theme)
  const vars = {
    first_name: SAMPLE_FIRST_NAME,
    amount_total: "1,640",
    currency: "USD",
    order_id: "EDG-20417",
  }
  const title = interpolate(
    thankYou.title || "You're all set, {first_name}!",
    vars,
  )
  const description = interpolate(
    thankYou.description ||
      `Your order is confirmed. We've emailed your passes for ${event.name}.`,
    vars,
  )
  const backgroundImage = isSafeMediaUrl(thankYou.backgroundImageUrl)
    ? thankYou.backgroundImageUrl
    : null
  const iconUrl = isSafeMediaUrl(thankYou.iconUrl) ? thankYou.iconUrl : null
  const ThankYouIcon = getRegistryIcon(thankYou.iconName) ?? CheckCircle
  const iconColor = thankYou.iconColor ?? thankYou.accentColor
  const outerStyle: CSSProperties =
    !backgroundImage && thankYou.backgroundColor
      ? { backgroundColor: thankYou.backgroundColor }
      : {}

  return (
    <section
      data-screen="thank-you"
      className="relative flex min-h-svh w-full items-center justify-center overflow-hidden bg-background px-6 py-12"
      style={outerStyle}
    >
      <ThemeBackgroundLayer background={theme.backgrounds?.thank_you} />
      {backgroundImage && (
        // biome-ignore lint/performance/noImgElement: arbitrary tenant media host
        <img
          src={backgroundImage}
          alt=""
          className="absolute inset-0 size-full object-cover"
          decoding="async"
        />
      )}
      <Card
        className="relative w-full min-w-0 max-w-xl overflow-hidden rounded-2xl p-6 text-center sm:p-12"
        style={thankYou.textColor ? { color: thankYou.textColor } : undefined}
      >
        {thankYou.iconShow && (
          <div
            data-thank-you-icon=""
            className="mx-auto mb-4 flex size-16 items-center justify-center overflow-hidden rounded-full bg-success-muted text-success"
            style={iconColor ? { color: iconColor } : undefined}
          >
            {iconUrl ? (
              // biome-ignore lint/performance/noImgElement: arbitrary tenant media host
              <img
                src={iconUrl}
                alt=""
                className="size-10 object-contain"
                decoding="async"
              />
            ) : (
              <ThankYouIcon className="size-9" aria-hidden="true" />
            )}
          </div>
        )}
        <h1
          data-edgeos-part="page-title"
          className="text-2xl font-semibold tracking-tight break-words sm:text-3xl"
        >
          {title}
        </h1>
        <p
          className={cn(
            "mx-auto mt-3 max-w-lg text-sm break-words",
            !thankYou.textColor && "text-muted-foreground",
          )}
        >
          {description}
        </p>

        {thankYou.showOrderSummary && (
          <div className="mt-6 rounded-xl border bg-background/50 p-4 text-left text-sm">
            <p className="mb-2 font-medium">Order summary</p>
            <ul className="space-y-1">
              <li className="flex justify-between gap-3">
                <span>Full month</span>
                <span className="opacity-70">×1</span>
              </li>
              <li className="flex justify-between gap-3">
                <span>Day pass</span>
                <span className="opacity-70">×2</span>
              </li>
            </ul>
            <div className="mt-3 flex justify-between gap-3 border-t pt-3 font-semibold">
              <span>Total</span>
              <span>$1,640 USD</span>
            </div>
          </div>
        )}

        {thankYou.ctaShow && (
          <Button
            // A long custom label wraps inside the card instead of
            // pushing the button past its edge.
            className="mt-8 h-auto min-h-9 max-w-full whitespace-normal"
            style={
              thankYou.accentColor
                ? { backgroundColor: thankYou.accentColor }
                : undefined
            }
          >
            <Ticket aria-hidden="true" />
            {thankYou.ctaLabel
              ? interpolate(thankYou.ctaLabel, vars)
              : "View my passes"}
          </Button>
        )}
      </Card>
    </section>
  )
}

// ─── Coming soon ────────────────────────────────────────────────────────────

const COUNTDOWN = [
  { value: "42", label: "Days" },
  { value: "18", label: "Hours" },
  { value: "07", label: "Minutes" },
] as const

export function ComingSoonScreen({ event }: { event: PreviewEventInfo }) {
  const theme = useResolvedTheme()
  const background = hasVisibleSurfaceBackground(theme.backgrounds?.portal)
    ? theme.backgrounds?.portal
    : theme.backgrounds?.login

  return (
    <div
      data-screen="coming-soon"
      className="relative flex min-h-svh flex-col items-center justify-center overflow-hidden bg-background px-6 py-12"
    >
      <ThemeBackgroundLayer background={background} />
      <div className="relative flex w-full min-w-0 max-w-md flex-col items-center gap-8 text-center">
        <PreviewLogo
          url={event.logoUrl}
          name={event.name}
          className={event.logoUrl ? "h-16 w-48" : "size-14 text-base"}
        />
        <div className="space-y-3">
          <Eyebrow>Coming soon</Eyebrow>
          <h1
            data-edgeos-part="page-title"
            className="text-3xl font-bold tracking-tight break-words text-heading sm:text-4xl"
          >
            {event.name}
          </h1>
          {event.tagline && (
            <p className="break-words text-heading-secondary">
              {event.tagline}
            </p>
          )}
        </div>

        <Card className={cn(GRID_CARD, "w-full")}>
          <CardContent className={cn(CARD_PAD, "space-y-5")}>
            <div className="grid grid-cols-3 gap-2 sm:gap-3">
              {COUNTDOWN.map((unit) => (
                <div
                  key={unit.label}
                  className="min-w-0 rounded-[var(--radius)] bg-muted/60 py-3"
                >
                  <p className="text-2xl font-semibold text-heading tabular-nums sm:text-3xl">
                    {unit.value}
                  </p>
                  <p className="portal-eyebrow text-[11px] text-muted-foreground">
                    {unit.label}
                  </p>
                </div>
              ))}
            </div>
            <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-sm text-muted-foreground">
              {event.dates && (
                <span className="inline-flex items-center gap-1.5">
                  <CalendarDays
                    className="size-4 shrink-0"
                    aria-hidden="true"
                  />
                  {event.dates}
                </span>
              )}
              {event.location && (
                <span className="inline-flex min-w-0 items-center gap-1.5">
                  <MapPin className="size-4 shrink-0" aria-hidden="true" />
                  <span className="min-w-0 break-words">{event.location}</span>
                </span>
              )}
            </div>
            <form
              className="flex flex-wrap gap-2"
              onSubmit={(formEvent) => formEvent.preventDefault()}
            >
              <Input
                type="email"
                aria-label="Email"
                placeholder="you@example.com"
                className="min-w-0 flex-1 basis-32"
              />
              <Button type="submit" className="max-w-full">
                <Hourglass aria-hidden="true" />
                Notify me
              </Button>
            </form>
          </CardContent>
        </Card>
        <p className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
          <FileText className="size-3.5" aria-hidden="true" />
          Applications open soon
        </p>
      </div>
    </div>
  )
}
