import { THEME_PREVIEW_MESSAGE_TYPE } from "@edgeos/shared-theme"
import { afterEach, describe, expect, it } from "vitest"
import {
  getAllowedPreviewOrigins,
  isAllowedPreviewOrigin,
  isThemePreviewMode,
  PREVIEW_ORIGINS_META_NAME,
  parseThemePreviewMessage,
} from "./theme-preview"

describe("parseThemePreviewMessage", () => {
  it("keeps accepting theme-only messages", () => {
    expect(
      parseThemePreviewMessage({
        type: THEME_PREVIEW_MESSAGE_TYPE,
        theme: { preset: "default" },
      }),
    ).toEqual({
      type: THEME_PREVIEW_MESSAGE_TYPE,
      theme: { preset: "default" },
    })
    expect(
      parseThemePreviewMessage({
        type: THEME_PREVIEW_MESSAGE_TYPE,
        theme: null,
      }),
    ).toEqual({ type: THEME_PREVIEW_MESSAGE_TYPE, theme: null })
  })

  it("reads a known page and sample gathering", () => {
    expect(
      parseThemePreviewMessage({
        type: THEME_PREVIEW_MESSAGE_TYPE,
        theme: {},
        page: "checkout",
        eventInfo: {
          name: "Solar Village",
          tagline: null,
          start_date: "2027-01-02",
          capacity: 40,
          logo_url: 5,
        },
      }),
    ).toEqual({
      type: THEME_PREVIEW_MESSAGE_TYPE,
      theme: {},
      page: "checkout",
      eventInfo: {
        name: "Solar Village",
        tagline: null,
        start_date: "2027-01-02",
      },
    })
  })

  it("drops unknown pages and malformed event info", () => {
    expect(
      parseThemePreviewMessage({
        type: THEME_PREVIEW_MESSAGE_TYPE,
        theme: {},
        page: "admin",
        eventInfo: ["nope"],
      }),
    ).toEqual({ type: THEME_PREVIEW_MESSAGE_TYPE, theme: {} })
  })

  it("passes an explicit eventInfo reset through", () => {
    expect(
      parseThemePreviewMessage({
        type: THEME_PREVIEW_MESSAGE_TYPE,
        theme: {},
        eventInfo: null,
      })?.eventInfo,
    ).toBeNull()
  })
})

describe("isThemePreviewMode", () => {
  it("is on for the studio preview route", () => {
    window.history.replaceState(null, "", "/studio-preview?page=home")
    expect(isThemePreviewMode()).toBe(true)
    window.history.replaceState(null, "", "/portal")
    expect(isThemePreviewMode()).toBe(false)
  })
})

describe("getAllowedPreviewOrigins", () => {
  afterEach(() => {
    document.head.innerHTML = ""
  })

  it("allows the backoffice origins the server renders at runtime", () => {
    const meta = document.createElement("meta")
    meta.name = PREVIEW_ORIGINS_META_NAME
    meta.content = "https://admin.example.org/theme, not a url"
    document.head.appendChild(meta)

    expect(getAllowedPreviewOrigins()).toContain("https://admin.example.org")
    expect(isAllowedPreviewOrigin("https://admin.example.org")).toBe(true)
    expect(isAllowedPreviewOrigin("https://evil.example.org")).toBe(false)
  })
})
