import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import type { PopupPublic } from "@/client"
import { EventCard } from "./EventCard"

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

let resolvedTheme: Record<string, unknown> = {}

vi.mock("@/providers/themeProvider", () => ({
  useResolvedTheme: () => resolvedTheme,
}))

const popup = {
  id: "popup-1",
  name: "Test gathering",
  slug: "test-gathering",
} as PopupPublic

describe("EventCard withdrawn state", () => {
  it("does not offer to resume a withdrawn application", () => {
    render(
      <EventCard popup={popup} status="withdrawn">
        <EventCard.ApplyButton onClick={vi.fn()} />
      </EventCard>,
    )
    expect(screen.queryByRole("button")).toBeNull()
  })
  it("still offers to continue a draft application", () => {
    render(
      <EventCard popup={popup} status="draft">
        <EventCard.ApplyButton onClick={vi.fn()} />
      </EventCard>,
    )
    expect(screen.getByRole("button", { name: "cta.draft" })).toBeTruthy()
  })
})

describe("EventCard theme surface", () => {
  it("paints the theme's hero background behind the card content", () => {
    resolvedTheme = {
      backgrounds: { hero: { type: "solid", color: "#123456" } },
    }

    const { container } = render(
      <EventCard popup={popup}>
        <EventCard.Content>
          <EventCard.Title />
        </EventCard.Content>
      </EventCard>,
    )

    const card = container.querySelector('[data-edgeos-part="event-card"]')
    const layer = card?.querySelector('[data-edgeos-part="background-layer"]')
    expect(card?.classList).toContain("relative")
    expect(layer?.parentElement).toBe(card)
    expect((layer as HTMLElement).style.backgroundColor).toBe("rgb(18, 52, 86)")
    // The content stacks above the absolutely positioned layer.
    expect(layer?.nextElementSibling?.classList).toContain("z-10")
  })

  it("renders no layer without a hero background", () => {
    resolvedTheme = {}

    const { container } = render(
      <EventCard popup={popup}>
        <EventCard.Title />
      </EventCard>,
    )

    expect(
      container.querySelector('[data-edgeos-part="background-layer"]'),
    ).toBeNull()
  })

  it("marks the gathering name as the page title", () => {
    resolvedTheme = {}
    render(
      <EventCard popup={popup}>
        <EventCard.Title />
      </EventCard>,
    )

    expect(
      screen.getByRole("heading", { name: "Test gathering" }).dataset
        .edgeosPart,
    ).toBe("page-title")
  })
})

describe("EventCard empty fields", () => {
  it("renders no location, tagline or date rows when those fields are empty", () => {
    resolvedTheme = {}
    const { container } = render(
      <EventCard
        popup={
          {
            ...popup,
            location: "  ",
            tagline: "",
            start_date: null,
            end_date: null,
          } as PopupPublic
        }
      >
        <EventCard.Content>
          <EventCard.Title />
          <EventCard.Tagline />
          <EventCard.Location />
          <EventCard.DateRange />
        </EventCard.Content>
      </EventCard>,
    )

    // Neither the map pin nor the calendar icon may be left behind alone.
    expect(container.querySelector("svg")).toBeNull()
    expect(container.querySelector("p")).toBeNull()
  })

  it("renders the location row with its pin when a location is set", () => {
    resolvedTheme = {}
    render(
      <EventCard popup={{ ...popup, location: "Lisbon" } as PopupPublic}>
        <EventCard.Location />
      </EventCard>,
    )
    expect(screen.getByText("Lisbon")).toBeTruthy()
  })
})

describe("EventCard text over hero media", () => {
  const richPopup = {
    ...popup,
    tagline: "Three weeks of deep coworking",
    location: "Mandrem Beach, Goa",
  } as PopupPublic

  const renderCard = () =>
    render(
      <EventCard popup={richPopup}>
        <EventCard.Content>
          <EventCard.Tagline />
          <EventCard.Location />
        </EventCard.Content>
      </EventCard>,
    )

  const mediaHero = (overlay_color: string) => ({
    backgrounds: {
      hero: {
        type: "media",
        media_url: "https://example.com/hero.jpg",
        overlay_color,
        overlay_opacity: 25,
      },
    },
  })

  it("gives the secondary lines the ink that reads on a dark overlay, over a scrim", () => {
    resolvedTheme = mediaHero("#210f04")

    const { container } = renderCard()

    const card = container.querySelector(
      '[data-edgeos-part="event-card"]',
    ) as HTMLElement
    expect(card.style.getPropertyValue("--event-card-ink")).toBe("#ffffff")
    const tagline = screen.getByText("Three weeks of deep coworking")
    expect(tagline.className).toContain("text-[color:var(--event-card-ink)]")
    // Through a utility, never an inline color: Custom CSS still wins.
    expect(tagline.style.color).toBe("")
    const location = screen.getByText("Mandrem Beach, Goa").parentElement
    expect(location?.className).toContain("text-[color:var(--event-card-ink)]")
    expect(container.querySelector("[data-event-card-scrim]")).not.toBeNull()
  })

  it("uses dark ink on a light overlay", () => {
    resolvedTheme = mediaHero("#ffffff")

    const { container } = renderCard()

    const card = container.querySelector(
      '[data-edgeos-part="event-card"]',
    ) as HTMLElement
    expect(card.style.getPropertyValue("--event-card-ink")).toBe("#0f172a")
  })

  it("keeps the theme's text tokens on non-media heroes", () => {
    resolvedTheme = {
      backgrounds: { hero: { type: "solid", color: "#123456" } },
    }

    const { container } = renderCard()

    expect(
      screen.getByText("Three weeks of deep coworking").className,
    ).not.toContain("--event-card-ink")
    expect(container.querySelector("[data-event-card-scrim]")).toBeNull()
  })
})

describe("EventCard hero image fit", () => {
  const withImage = {
    ...popup,
    image_url: "https://example.com/island.png",
  } as PopupPublic

  function renderImage() {
    return render(
      <EventCard popup={withImage}>
        <EventCard.Image />
      </EventCard>,
    )
  }

  it("covers the panel by default and exposes the image hook", () => {
    resolvedTheme = {}
    const { container } = renderImage()
    const panel = container.querySelector(
      '[data-edgeos-part="event-card-image"]',
    )
    expect(panel).not.toBeNull()
    const img = panel?.querySelector("img")
    expect(img?.className).toContain("object-cover")
    expect(img?.className).not.toContain("object-contain")
  })

  it("fits the whole image with preserved aspect ratio when the theme asks for contain", () => {
    resolvedTheme = { layout: { hero_image_fit: "contain" } }
    const { container } = renderImage()
    const img = container.querySelector(
      '[data-edgeos-part="event-card-image"] img',
    ) as HTMLImageElement | null
    expect(img?.className).toContain("object-contain")
    expect(img?.className).toContain("h-auto")
    expect(img?.className).toContain("w-auto")
    expect(img?.className).not.toContain("object-cover")
  })

  it("renders no image panel when the theme hides it", () => {
    resolvedTheme = { layout: { hero_image_fit: "hidden" } }
    const { container } = renderImage()
    expect(
      container.querySelector('[data-edgeos-part="event-card-image"]'),
    ).toBeNull()
    expect(container.querySelector("img")).toBeNull()
  })
})
