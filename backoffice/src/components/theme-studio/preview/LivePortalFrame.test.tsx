import {
  STUDIO_PREVIEW_NAVIGATE_MESSAGE_TYPE,
  THEME_PREVIEW_MESSAGE_TYPE,
  THEME_PREVIEW_READY_MESSAGE_TYPE,
  type ThemeConfig,
} from "@edgeos/shared-theme"
import { render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { TooltipProvider } from "@/components/ui/tooltip"
import { computeEffectiveTheme } from "../themeHelpers"
import { PREVIEW_PAGES, type StudioPreviewEventInfo } from "../types"
import { InstantPreviewCanvas } from "./InstantPreviewCanvas"
import { LivePortalFrame } from "./LivePortalFrame"

const SAMPLE_EVENT_INFO: StudioPreviewEventInfo = {
  name: "Edge Esmeralda",
  tagline: "A curated month of talks and workshops.",
  location: "Healdsburg, CA",
  slug: "esmeralda",
  tenantName: "Edge Org",
  flowName: "General Passes",
  flowSlug: "general",
  image_url: "https://example.com/banner.jpg",
  logo_url: "https://example.com/logo.svg",
}

const SAMPLE_THEME: ThemeConfig = computeEffectiveTheme(null, {
  schema_version: 2,
  preset: "clean_studio",
})

function dispatchIframeMessage(origin: string, data: unknown, source: unknown) {
  const event = new MessageEvent("message", { origin, data })
  Object.defineProperty(event, "source", { value: source })
  window.dispatchEvent(event)
}

describe("LivePortalFrame", () => {
  beforeEach(() => {
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((cb) => {
      cb(0)
      return 1
    })
    vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => {})
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("keeps iframe src stable across page switches, verifies event.source, and syncs iframe navigation", async () => {
    const onPageChange = vi.fn()
    const { rerender } = render(
      <TooltipProvider>
        <LivePortalFrame
          portalBaseUrl="http://demo.localhost:3000"
          page="home"
          onPageChange={onPageChange}
          eventInfo={SAMPLE_EVENT_INFO}
          effectiveTheme={SAMPLE_THEME}
        />
      </TooltipProvider>,
    )

    const iframe = screen.getByTitle("Live Portal Preview") as HTMLIFrameElement
    expect(iframe.src).toBe(
      "http://demo.localhost:3000/studio-preview?studio_preview=1",
    )
    expect(screen.getByTestId("live-preview-address")).toHaveTextContent(
      "demo.localhost:3000 · Portal Home",
    )
    expect(
      screen.getByRole("link", { name: /open live portal in new tab/i }),
    ).toHaveAttribute(
      "href",
      "http://demo.localhost:3000/portal/esmeralda?studio_preview=1",
    )

    const postMessageMock = vi.fn()
    const fakeIframeWin = { postMessage: postMessageMock }
    Object.defineProperty(iframe, "contentWindow", {
      value: fakeIframeWin,
      configurable: true,
    })

    // Messages from an unknown source are ignored
    dispatchIframeMessage(
      "http://demo.localhost:3000",
      { type: THEME_PREVIEW_READY_MESSAGE_TYPE },
      { postMessage: vi.fn() },
    )
    expect(postMessageMock).not.toHaveBeenCalled()

    // Simulate Portal ready handshake from the actual iframe window
    dispatchIframeMessage(
      "http://demo.localhost:3000",
      { type: THEME_PREVIEW_READY_MESSAGE_TYPE },
      fakeIframeWin,
    )

    await waitFor(() => {
      expect(postMessageMock).toHaveBeenCalledWith(
        {
          type: THEME_PREVIEW_MESSAGE_TYPE,
          theme: SAMPLE_THEME,
          page: "home",
          eventInfo: SAMPLE_EVENT_INFO,
        },
        "http://demo.localhost:3000",
      )
    })

    // Simulate internal navigation click inside the iframe
    dispatchIframeMessage(
      "http://demo.localhost:3000",
      { type: STUDIO_PREVIEW_NAVIGATE_MESSAGE_TYPE, page: "passes" },
      fakeIframeWin,
    )
    expect(onPageChange).toHaveBeenCalledWith("passes")

    // Invalid page ids are ignored
    onPageChange.mockClear()
    dispatchIframeMessage(
      "http://demo.localhost:3000",
      { type: STUDIO_PREVIEW_NAVIGATE_MESSAGE_TYPE, page: "nonexistent" },
      fakeIframeWin,
    )
    expect(onPageChange).not.toHaveBeenCalled()

    postMessageMock.mockClear()

    // Switch page — iframe DOM node and src stay identical, postMessage pushes new page
    rerender(
      <TooltipProvider>
        <LivePortalFrame
          portalBaseUrl="http://demo.localhost:3000"
          page="directory"
          onPageChange={onPageChange}
          eventInfo={SAMPLE_EVENT_INFO}
          effectiveTheme={SAMPLE_THEME}
        />
      </TooltipProvider>,
    )

    const iframeAfter = screen.getByTitle(
      "Live Portal Preview",
    ) as HTMLIFrameElement
    expect(iframeAfter).toBe(iframe)
    expect(iframeAfter.src).toBe(
      "http://demo.localhost:3000/studio-preview?studio_preview=1",
    )
    expect(screen.getByTestId("live-preview-address")).toHaveTextContent(
      "demo.localhost:3000 · Attendee Directory",
    )
    expect(
      screen.getByRole("link", { name: /open live portal in new tab/i }),
    ).toHaveAttribute(
      "href",
      "http://demo.localhost:3000/portal/esmeralda/attendees?studio_preview=1",
    )

    expect(postMessageMock).toHaveBeenCalledWith(
      {
        type: THEME_PREVIEW_MESSAGE_TYPE,
        theme: SAMPLE_THEME,
        page: "directory",
        eventInfo: SAMPLE_EVENT_INFO,
      },
      "http://demo.localhost:3000",
    )
  })

  it("does not postMessage with wildcard origin when portalBaseUrl is invalid", () => {
    render(
      <TooltipProvider>
        <LivePortalFrame
          portalBaseUrl="not a valid url"
          page="home"
          eventInfo={SAMPLE_EVENT_INFO}
          effectiveTheme={SAMPLE_THEME}
        />
      </TooltipProvider>,
    )

    const iframe = screen.getByTitle("Live Portal Preview") as HTMLIFrameElement
    const postMessageMock = vi.fn()
    const fakeIframeWin = { postMessage: postMessageMock }
    Object.defineProperty(iframe, "contentWindow", {
      value: fakeIframeWin,
      configurable: true,
    })

    dispatchIframeMessage(
      "http://demo.localhost:3000",
      { type: THEME_PREVIEW_READY_MESSAGE_TYPE },
      fakeIframeWin,
    )
    expect(postMessageMock).not.toHaveBeenCalled()
  })
})

describe("InstantPreviewCanvas", () => {
  it.each(PREVIEW_PAGES)("renders the $id ($label) page cleanly", ({ id }) => {
    render(
      <InstantPreviewCanvas
        effectiveTheme={SAMPLE_THEME}
        page={id}
        viewport="desktop"
        eventInfo={SAMPLE_EVENT_INFO}
      />,
    )
    expect(screen.getByTestId("instant-preview-canvas")).toBeInTheDocument()
  })

  it("removes dynamically injected Google Fonts link on unmount", () => {
    const { unmount } = render(
      <InstantPreviewCanvas
        effectiveTheme={{
          typography: { font_family: "Fraunces" },
        }}
        page="home"
        viewport="desktop"
        eventInfo={SAMPLE_EVENT_INFO}
      />,
    )

    const link = document.getElementById("edgeos-theme-studio-fonts")
    expect(link).not.toBeNull()
    expect(link?.getAttribute("href")).toContain("Fraunces")

    unmount()
    expect(document.getElementById("edgeos-theme-studio-fonts")).toBeNull()
  })
})
