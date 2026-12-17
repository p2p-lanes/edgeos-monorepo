import { describe, expect, it } from "vitest"
import { readThankYouConfig } from "./thank-you-config"

describe("readThankYouConfig", () => {
  it("reads the flat v2 fields the Studio and agents write", () => {
    expect(
      readThankYouConfig({
        title: "See you in Goa, {first_name}",
        description: "Your passes are on the way.",
        background_color: "#101820",
        background_image_url: "https://cdn.example.com/goa.jpg",
        text_color: "#fefefe",
        accent_color: "#f2aa4c",
        icon_name: "ticket",
        icon_url: "https://cdn.example.com/icon.svg",
        cta_label: "Open my passes",
        cta_url: "https://example.com/passes",
        show_order_summary: true,
      }),
    ).toEqual({
      title: "See you in Goa, {first_name}",
      description: "Your passes are on the way.",
      backgroundColor: "#101820",
      backgroundImageUrl: "https://cdn.example.com/goa.jpg",
      textColor: "#fefefe",
      accentColor: "#f2aa4c",
      iconShow: undefined,
      iconColor: undefined,
      iconName: "ticket",
      iconUrl: "https://cdn.example.com/icon.svg",
      ctaShow: undefined,
      ctaLabel: "Open my passes",
      ctaUrl: "https://example.com/passes",
      showOrderSummary: true,
    })
  })

  it("reads the nested runtime shape", () => {
    const config = readThankYouConfig({
      background: { color: "#000000", image_url: "/bg.jpg" },
      icon: { show: false, color: "#ff0000" },
      cta: { show: false, label: "Home", url: "/portal" },
    })
    expect(config).toMatchObject({
      backgroundColor: "#000000",
      backgroundImageUrl: "/bg.jpg",
      iconShow: false,
      iconColor: "#ff0000",
      ctaShow: false,
      ctaLabel: "Home",
      ctaUrl: "/portal",
    })
  })

  it("prefers the nested value when both shapes set a field", () => {
    const config = readThankYouConfig({
      background_color: "#111111",
      background: { color: "#222222" },
      cta_label: "Flat",
      cta: { label: "Nested" },
    })
    expect(config.backgroundColor).toBe("#222222")
    expect(config.ctaLabel).toBe("Nested")
  })

  it("falls back to the flat field when the nested one is blank", () => {
    const config = readThankYouConfig({
      background_color: "#111111",
      background: { color: "" },
      cta_label: "Flat",
      cta: { show: true },
    })
    expect(config.backgroundColor).toBe("#111111")
    expect(config.ctaLabel).toBe("Flat")
    expect(config.ctaShow).toBe(true)
  })

  it("leaves unset toggles undefined so each screen keeps its default", () => {
    expect(readThankYouConfig({}).showOrderSummary).toBeUndefined()
    expect(readThankYouConfig(undefined)).toMatchObject({
      ctaShow: undefined,
      iconShow: undefined,
      showOrderSummary: undefined,
    })
  })

  it("ignores malformed values", () => {
    const config = readThankYouConfig({
      background: "red",
      cta: ["x"],
      show_order_summary: "yes",
      title: 42,
    })
    expect(config.backgroundColor).toBeUndefined()
    expect(config.ctaLabel).toBeUndefined()
    expect(config.showOrderSummary).toBeUndefined()
    expect(config.title).toBeUndefined()
  })
})
