import {
  STUDIO_PREVIEW_NAVIGATE_MESSAGE_TYPE,
  THEME_PREVIEW_MESSAGE_TYPE,
} from "@edgeos/shared-theme"
import { act, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ThemeConfig } from "@/providers/themeProvider"
import StudioPreviewClient from "./StudioPreviewClient"

const STUDIO_ORIGIN = "http://localhost:5173"

function post(data: Record<string, unknown>, origin = STUDIO_ORIGIN) {
  act(() => {
    window.dispatchEvent(
      new MessageEvent("message", {
        data: { type: THEME_PREVIEW_MESSAGE_TYPE, theme: {}, ...data },
        origin,
        source: window,
      }),
    )
  })
}

function screenName() {
  return document.querySelector("[data-screen]")?.getAttribute("data-screen")
}

const root = () => document.documentElement

beforeEach(() => {
  window.history.replaceState(null, "", "/studio-preview")
  // The studio opens or frames the preview; jsdom only accepts a real Window
  // as a MessageEvent source, so the "studio" is this window itself.
  Object.defineProperty(window, "opener", {
    value: window,
    configurable: true,
  })
})

afterEach(() => {
  Object.defineProperty(window, "opener", { value: null, configurable: true })
  root().removeAttribute("style")
  root().removeAttribute("data-portal-shell")
  root().className = ""
  vi.restoreAllMocks()
})

describe("StudioPreviewClient", () => {
  it.each([
    ["home", "Hi Alex, here's your gathering"],
    ["login", "Welcome to Edge Gathering 2027"],
    ["passes", "Available tickets"],
    ["checkout", "Choose your tickets"],
    ["thank-you", "You're all set, Alex!"],
    ["coming-soon", "Notify me"],
    ["application", "Personal details"],
    ["events", "Gathering schedule"],
    ["directory", "Attendee directory"],
  ] as const)("renders the %s screen without a session or providers", (page, text) => {
    render(<StudioPreviewClient initialPage={page} />)

    expect(screenName()).toBe(page)
    expect(screen.getAllByText(text).length).toBeGreaterThan(0)
  })

  it("wraps portal screens in the chrome and exposes the theme hooks", () => {
    render(<StudioPreviewClient initialPage="home" />)

    for (const part of [
      "sidebar",
      "header",
      "main",
      "card",
      "event-card",
      "button-primary",
    ]) {
      expect(
        document.querySelector(`[data-edgeos-part="${part}"]`),
        part,
      ).not.toBeNull()
    }
    expect(
      document
        .querySelector("[data-portal-shell]")
        ?.getAttribute("data-portal-shell"),
    ).toBe("sidebar")
  })

  it("switches screens and applies the theme when the studio posts", () => {
    render(<StudioPreviewClient initialPage="home" />)
    expect(screenName()).toBe("home")

    post({
      page: "login",
      theme: {
        colors: { primary_color: "#00aa55" },
        layout: { login_layout: "centered" },
        branding: { login_headline: "Welcome to the Summit" },
      } satisfies ThemeConfig,
    })
    expect(screenName()).toBe("login")
    expect(
      document
        .querySelector('[data-edgeos-part="login-page"]')
        ?.getAttribute("data-login-layout"),
    ).toBe("centered")
    expect(
      document.querySelector('[data-edgeos-part="login-card"]'),
    ).not.toBeNull()
    expect(screen.getByText("Welcome to the Summit")).toBeTruthy()
    expect(root().style.getPropertyValue("--primary")).toBe("#00aa55")

    // A theme-only message (older studios) keeps the current screen.
    post({ theme: { colors: { primary_color: "#112233" } } })
    expect(screenName()).toBe("login")

    post({
      page: "thank-you",
      theme: { thank_you: { title: "See you soon, {first_name}" } },
    })
    expect(screenName()).toBe("thank-you")
    expect(screen.getByText("See you soon, Alex")).toBeTruthy()
  })

  it("mirrors the theme's hero image fit on the home card", () => {
    render(<StudioPreviewClient initialPage="home" />)
    const imagePanel = () =>
      document.querySelector('[data-edgeos-part="event-card-image"]')
    expect(imagePanel()?.getAttribute("data-fit")).toBe("cover")

    post({ page: "home", theme: { layout: { hero_image_fit: "contain" } } })
    expect(imagePanel()?.getAttribute("data-fit")).toBe("contain")

    post({ page: "home", theme: { layout: { hero_image_fit: "hidden" } } })
    expect(imagePanel()).toBeNull()
    expect(screen.getByText("Happening soon")).toBeTruthy()
  })

  it("follows the portal shell and the studio's sample gathering", () => {
    render(<StudioPreviewClient initialPage="home" />)

    post({
      page: "events",
      theme: { layout: { portal_shell: "top_nav" } },
      eventInfo: { name: "Solar Village", location: "Patagonia" },
    })

    expect(screenName()).toBe("events")
    expect(
      document.querySelector('[data-edgeos-part="top-nav"]'),
    ).not.toBeNull()
    expect(document.querySelector('[data-edgeos-part="sidebar"]')).toBeNull()
    expect(screen.getAllByText("Solar Village").length).toBeGreaterThan(0)
  })

  it("shows the checkout layout the theme picks", () => {
    render(<StudioPreviewClient initialPage="checkout" />)
    expect(screen.getByText("Scrolly layout")).toBeTruthy()

    post({ theme: { checkout_shell: "stepper" } })
    expect(screen.getByText("Stepper layout")).toBeTruthy()
  })

  it("ignores messages from origins outside the allow-list", () => {
    render(<StudioPreviewClient initialPage="home" />)

    post({ page: "login" }, "https://evil.example")

    expect(screenName()).toBe("home")
  })

  it("navigates from its own chrome and tells the studio", () => {
    const postMessage = vi.spyOn(window, "postMessage")
    render(<StudioPreviewClient initialPage="home" />)

    const sidebar = document.querySelector(
      '[data-edgeos-part="sidebar"]',
    ) as HTMLElement
    const passes = Array.from(sidebar.querySelectorAll("button")).find(
      (button) => button.textContent?.includes("Passes"),
    ) as HTMLButtonElement
    fireEvent.click(passes)

    expect(screenName()).toBe("passes")
    expect(postMessage).toHaveBeenCalledWith(
      { type: STUDIO_PREVIEW_NAVIGATE_MESSAGE_TYPE, page: "passes" },
      "*",
    )
  })

  it("closes every portal page with the branding footer, like the live shell", () => {
    render(<StudioPreviewClient initialPage="home" />)

    post({
      page: "passes",
      theme: { branding: { footer_text: "Edge City India 2026" } },
    })

    const footer = document.querySelector('[data-edgeos-part="footer"]')
    expect(footer?.textContent).toBe("Edge City India 2026")
    expect(footer?.closest('[data-edgeos-part="main"]')).not.toBeNull()

    post({ page: "passes", theme: {} })
    expect(document.querySelector('[data-edgeos-part="footer"]')).toBeNull()
  })

  it("exposes the navigation and typography hooks", () => {
    render(<StudioPreviewClient initialPage="home" />)

    for (const part of ["nav-item", "page-title", "eyebrow"]) {
      expect(
        document.querySelector(`[data-edgeos-part="${part}"]`),
        part,
      ).not.toBeNull()
    }
  })

  it("exposes the checkout hooks", () => {
    render(<StudioPreviewClient initialPage="checkout" />)

    for (const part of ["checkout-page", "checkout-step", "checkout-card"]) {
      expect(
        document.querySelector(`[data-edgeos-part="${part}"]`),
        part,
      ).not.toBeNull()
    }
  })

  it("previews flat thank-you fields exactly as the live page reads them", () => {
    render(<StudioPreviewClient initialPage="thank-you" />)

    post({
      page: "thank-you",
      theme: {
        thank_you: {
          background_color: "#101820",
          cta_label: "Open my passes",
          show_order_summary: false,
        },
      },
    })

    const section = document.querySelector(
      '[data-screen="thank-you"]',
    ) as HTMLElement
    expect(section.style.backgroundColor).toBe("rgb(16, 24, 32)")
    expect(screen.getByRole("button", { name: "Open my passes" })).toBeTruthy()
    expect(screen.queryByText("Order summary")).toBeNull()

    post({
      page: "thank-you",
      theme: {
        thank_you: { cta: { show: false }, show_order_summary: true },
      },
    })
    expect(screen.queryByRole("button", { name: /passes/i })).toBeNull()
    expect(screen.getByText("Order summary")).toBeTruthy()
  })

  it("uses the theme's light logo when a dark logo is missing on dark themes", () => {
    render(<StudioPreviewClient initialPage="login" />)

    post({
      page: "login",
      theme: {
        colors: { mode: "dark" },
        branding: { logo_light_url: "https://cdn.example.com/light.png" },
      },
    })

    const logo = document.querySelector(
      '[data-edgeos-part="login-page"] img[src="https://cdn.example.com/light.png"]',
    )
    expect(logo).not.toBeNull()
  })
})
