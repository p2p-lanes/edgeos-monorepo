import { render } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import { ThemeBackgroundLayer } from "./ThemeBackgroundLayer"

function layer(container: HTMLElement) {
  return container.querySelector<HTMLElement>("[data-theme-background]")
}

describe("ThemeBackgroundLayer", () => {
  it.each([
    ["no background", undefined],
    ["type none", { type: "none" as const }],
    ["media without a url", { type: "media" as const }],
    [
      "media with an unsafe url",
      { type: "media" as const, media_url: "javascript:alert(1)" },
    ],
  ])("renders nothing for %s", (_label, background) => {
    const { container } = render(
      <ThemeBackgroundLayer background={background} />,
    )
    expect(container.firstChild).toBeNull()
  })

  it("paints a solid colour", () => {
    const { container } = render(
      <ThemeBackgroundLayer background={{ type: "solid", color: "#123456" }} />,
    )
    const el = layer(container)
    expect(el?.dataset.themeBackground).toBe("solid")
    expect(el?.style.backgroundColor).toBe("rgb(18, 52, 86)")
    expect(el?.getAttribute("aria-hidden")).toBe("true")
  })

  it("builds an ambient gradient from the brand tokens", () => {
    const { container } = render(
      <ThemeBackgroundLayer
        background={{
          type: "gradient",
          gradient_preset: "radial_glow",
          gradient_intensity: 40,
        }}
        className="z-0"
      />,
    )
    const el = layer(container)
    expect(el?.dataset.themeBackground).toBe("gradient")
    expect(el?.className).toContain("z-0")
    const style = el?.getAttribute("style") ?? ""
    expect(style).toContain("radial-gradient")
    expect(style).toContain("var(--primary) 40%")
  })

  it("tiles a tinted texture at the configured opacity", () => {
    const { container } = render(
      <ThemeBackgroundLayer
        background={{
          type: "texture",
          texture: "dots",
          texture_tint: "#ff0000",
          texture_scale: "lg",
          texture_opacity: 30,
        }}
      />,
    )
    const el = layer(container)
    expect(el?.dataset.themeBackground).toBe("texture")
    expect(el?.style.opacity).toBe("0.3")
    const style = el?.getAttribute("style") ?? ""
    expect(style).toContain("data:image/svg+xml")
    // The tint is URL-encoded inside the SVG data URI.
    expect(style).toContain("%23ff0000")
    expect(el?.style.backgroundRepeat).toBe("repeat")
  })

  it("defaults the texture opacity to 15%", () => {
    const { container } = render(
      <ThemeBackgroundLayer
        background={{ type: "texture", texture: "grid" }}
      />,
    )
    expect(layer(container)?.style.opacity).toBe("0.15")
  })

  it("renders image media with focal point, blur, scrim and vignette", () => {
    const { container } = render(
      <ThemeBackgroundLayer
        background={{
          type: "media",
          media_type: "image",
          media_url: "https://cdn.example.com/hero.jpg",
          focal_point: "30% 70%",
          blur_px: 6,
          overlay_color: "#000000",
          overlay_opacity: 40,
          overlay_vignette: true,
        }}
      />,
    )
    const img = container.querySelector("img")
    expect(img?.getAttribute("src")).toBe("https://cdn.example.com/hero.jpg")
    expect(img?.getAttribute("alt")).toBe("")
    expect(img?.className).toContain("object-cover")
    expect(img?.style.objectPosition).toBe("30% 70%")
    expect(img?.style.filter).toBe("blur(6px)")

    const scrim = container.querySelector<HTMLElement>(
      "[data-theme-background-scrim]",
    )
    expect(scrim?.style.backgroundColor).toBe("rgb(0, 0, 0)")
    expect(scrim?.style.opacity).toBe("0.4")
    expect(
      container.querySelector("[data-theme-background-vignette]"),
    ).not.toBeNull()
  })

  it("falls back to a centred focal point when the value is malformed", () => {
    const { container } = render(
      <ThemeBackgroundLayer
        background={{
          type: "media",
          media_url: "/images/bg.png",
          focal_point: "center; background: red",
        }}
      />,
    )
    expect(container.querySelector("img")?.style.objectPosition).toBe("50% 50%")
    expect(container.querySelector("[data-theme-background-scrim]")).toBeNull()
  })

  it("autoplays muted, looping, inline video", () => {
    const { container } = render(
      <ThemeBackgroundLayer
        background={{
          type: "media",
          media_type: "video",
          media_url: "https://cdn.example.com/loop.mp4",
        }}
      />,
    )
    const video = container.querySelector("video")
    expect(video).not.toBeNull()
    expect(video?.autoplay).toBe(true)
    expect(video?.loop).toBe(true)
    expect(video?.muted).toBe(true)
    expect(video?.hasAttribute("playsinline")).toBe(true)
  })

  it("drops background video when the user prefers reduced motion", () => {
    const spy = vi.spyOn(window, "matchMedia").mockImplementation(
      (query: string) =>
        ({
          matches: query.includes("prefers-reduced-motion"),
          media: query,
          onchange: null,
          addListener: vi.fn(),
          removeListener: vi.fn(),
          addEventListener: vi.fn(),
          removeEventListener: vi.fn(),
          dispatchEvent: vi.fn(),
        }) as MediaQueryList,
    )
    const { container } = render(
      <ThemeBackgroundLayer
        background={{
          type: "media",
          media_type: "video",
          media_url: "https://cdn.example.com/loop.mp4",
          overlay_color: "#000000",
          overlay_opacity: 20,
        }}
      />,
    )
    expect(container.querySelector("video")).toBeNull()
    // The scrim still renders so overlaid text keeps its contrast.
    expect(
      container.querySelector("[data-theme-background-scrim]"),
    ).not.toBeNull()
    spy.mockRestore()
  })
})
