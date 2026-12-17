import { THEME_PREVIEW_MESSAGE_TYPE } from "@edgeos/shared-theme"
import { act, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import ThemeProvider, { type ThemeConfig } from "./themeProvider"

const tenantState = vi.hoisted(() => ({
  theme: null as ThemeConfig | null,
}))

// No tenant unless a test sets one, like a page outside TenantProvider.
vi.mock("./tenantProvider", () => ({
  useOptionalTenant: () =>
    tenantState.theme
      ? {
          tenantId: "tenant-1",
          tenantSlug: "demo",
          tenant: { id: "tenant-1", theme_config: tenantState.theme },
          isLoading: false,
          error: null,
        }
      : null,
}))

const portalBackground = "rgb(245 245 245)"
const darkConfig: ThemeConfig = {
  colors: { mode: "dark", primary_color: "#112233" },
}
const lightConfig: ThemeConfig = {
  colors: { mode: "light", primary_color: "#445566" },
}

beforeEach(() => {
  tenantState.theme = null
  document.head.innerHTML = ""
  document.body.style.fontFamily = ""
  document.documentElement.style.cssText = ""
})

afterEach(() => {
  document.head.innerHTML = ""
  document.documentElement.style.cssText = ""
})

function renderLocalTheme(config: ThemeConfig, label: string) {
  render(
    <ThemeProvider config={config} scope="local">
      <span>{label}</span>
    </ThemeProvider>,
  )
  return screen.getByText(label).parentElement
}

describe("ThemeProvider", () => {
  it("applies a gathering palette to the document by default", () => {
    render(
      <ThemeProvider config={darkConfig}>
        <span>Gathering page</span>
      </ThemeProvider>,
    )

    expect(
      document.documentElement.style.getPropertyValue("--background"),
    ).toBe("oklch(0.145 0 0)")
  })

  it.each([
    ["light", lightConfig, "oklch(1 0 0)", "oklch(0.145 0 0)"],
    ["dark", darkConfig, "oklch(0.145 0 0)", "oklch(0.985 0 0)"],
  ])("keeps a %s flow palette on its local checkout subtree", (mode, config, background, foreground) => {
    document.documentElement.style.setProperty("--background", portalBackground)
    const checkoutScope = renderLocalTheme(config, `${mode} checkout`)

    expect(checkoutScope?.style.getPropertyValue("--background")).toBe(
      background,
    )
    expect(checkoutScope?.style.getPropertyValue("--foreground")).toBe(
      foreground,
    )
    expect(
      document.documentElement.style.getPropertyValue("--background"),
    ).toBe(portalBackground)
    expect(checkoutScope?.classList).toContain("text-foreground")
  })

  it("keeps explicit checkout nav text ahead of a different primary foreground", () => {
    const checkoutScope = renderLocalTheme(
      {
        colors: {
          mode: "dark",
          primary_color: "#112233",
          primary_foreground_color: "#fefefe",
          checkout_nav_text_color: "#abcdef",
        },
      },
      "Custom checkout navigation",
    )

    expect(checkoutScope?.style.getPropertyValue("--checkout-nav-text")).toBe(
      "#abcdef",
    )
    expect(
      checkoutScope?.style.getPropertyValue("--checkout-badge-title"),
    ).toBe("#abcdef")
    expect(
      checkoutScope?.style.getPropertyValue("--checkout-badge-title-disabled"),
    ).toBe("color-mix(in srgb, #abcdef 70%, transparent)")
    expect(checkoutScope?.style.getPropertyValue("--primary-foreground")).toBe(
      "#fefefe",
    )
  })

  it("uses primary foreground for nav and badge titles only as a fallback", () => {
    const checkoutScope = renderLocalTheme(
      {
        colors: {
          mode: "dark",
          primary_color: "#112233",
          primary_foreground_color: "#fefefe",
        },
      },
      "Fallback checkout navigation",
    )

    expect(checkoutScope?.style.getPropertyValue("--checkout-nav-text")).toBe(
      "#fefefe",
    )
    expect(
      checkoutScope?.style.getPropertyValue("--checkout-badge-title"),
    ).toBe("#fefefe")
  })

  it("loads configured Google fonts without leaking local flow fonts to the document", () => {
    const checkoutScope = renderLocalTheme(
      {
        typography: {
          font_family: "Inter",
          font_heading_family: "Playfair Display",
        },
      },
      "Branded checkout",
    )

    expect(checkoutScope?.style.getPropertyValue("--theme-font-family")).toBe(
      '"Inter", system-ui, sans-serif',
    )
    expect(document.body.style.fontFamily).toBe("")
    expect(
      document.head.querySelectorAll('link[href*="fonts.googleapis.com/css2"]'),
    ).toHaveLength(1)
  })

  it("applies a document font and restores it on unmount", () => {
    const { unmount } = render(
      <ThemeProvider config={{ typography: { font_family: "Inter" } }}>
        <span>Document font</span>
      </ThemeProvider>,
    )

    expect(document.body.style.fontFamily).toBe(
      '"Inter", system-ui, sans-serif',
    )
    unmount()
    expect(document.body.style.fontFamily).toBe("")
  })

  it("applies the theme font to the local scope wrapper", () => {
    const scope = renderLocalTheme(
      { typography: { font_family: "Inter" } },
      "checkout font",
    )
    expect(scope?.style.fontFamily).toBe('"Inter", system-ui, sans-serif')
    expect(scope?.style.getPropertyValue("--font-sans")).toBe(
      '"Inter", system-ui, sans-serif',
    )
    expect(document.body.style.fontFamily).toBe("")
  })

  describe("custom CSS", () => {
    const customCssConfig: ThemeConfig = {
      custom_css: '[data-edgeos-part="card"] { border-width: 3px; }',
    }

    it("injects sanitized custom CSS into the document head", () => {
      const { rerender } = render(
        <ThemeProvider
          config={{
            custom_css:
              '@import url("https://evil.example/x.css"); [data-edgeos-part="card"] { background: url(javascript:alert(1)); }</style><script>',
          }}
        >
          <span>Portal</span>
        </ThemeProvider>,
      )

      const style = document.getElementById("edgeos-custom-css")
      expect(style?.tagName).toBe("STYLE")
      expect(style?.parentElement).toBe(document.head)
      expect(style?.textContent).toContain('[data-edgeos-part="card"]')
      expect(style?.textContent).not.toMatch(
        /@import|javascript:|<\/style|<script/i,
      )

      // Live preview updates rewrite the same element in place.
      rerender(
        <ThemeProvider config={customCssConfig}>
          <span>Portal</span>
        </ThemeProvider>,
      )
      expect(document.getElementById("edgeos-custom-css")).toBe(style)
      expect(style?.textContent).toBe(customCssConfig.custom_css)
    })

    it("removes the custom CSS when the kill-switch is off", () => {
      const { rerender, unmount } = render(
        <ThemeProvider config={customCssConfig}>
          <span>Portal</span>
        </ThemeProvider>,
      )
      expect(document.getElementById("edgeos-custom-css")).not.toBeNull()

      rerender(
        <ThemeProvider
          config={{ ...customCssConfig, custom_css_enabled: false }}
        >
          <span>Portal</span>
        </ThemeProvider>,
      )
      expect(document.getElementById("edgeos-custom-css")).toBeNull()

      rerender(
        <ThemeProvider config={customCssConfig}>
          <span>Portal</span>
        </ThemeProvider>,
      )
      expect(document.getElementById("edgeos-custom-css")).not.toBeNull()

      unmount()
      expect(document.getElementById("edgeos-custom-css")).toBeNull()
    })

    it("mutes the server-rendered tenant custom CSS while mounted", () => {
      const ssrStyle = document.createElement("style")
      ssrStyle.id = "edgeos-tenant-custom-css"
      document.head.appendChild(ssrStyle)

      const { unmount } = render(
        <ThemeProvider config={{ custom_css_enabled: false }}>
          <span>Portal</span>
        </ThemeProvider>,
      )
      expect(ssrStyle.getAttribute("media")).toBe("not all")

      unmount()
      expect(ssrStyle.hasAttribute("media")).toBe(false)
    })

    it("reuses the server-rendered tag when its CSS is identical", () => {
      const ssrStyle = document.createElement("style")
      ssrStyle.id = "edgeos-tenant-custom-css"
      ssrStyle.textContent = customCssConfig.custom_css ?? ""
      document.head.appendChild(ssrStyle)

      const { rerender, unmount } = render(
        <ThemeProvider config={customCssConfig}>
          <span>Portal</span>
        </ThemeProvider>,
      )
      // No second identical copy: the SSR tag stays the active stylesheet.
      expect(document.getElementById("edgeos-custom-css")).toBeNull()
      expect(ssrStyle.hasAttribute("media")).toBe(false)
      expect(document.head.querySelectorAll("style")).toHaveLength(1)

      const override = '[data-edgeos-part="card"] { border-width: 1px; }'
      rerender(
        <ThemeProvider config={{ custom_css: override }}>
          <span>Portal</span>
        </ThemeProvider>,
      )
      expect(document.getElementById("edgeos-custom-css")?.textContent).toBe(
        override,
      )
      expect(ssrStyle.getAttribute("media")).toBe("not all")

      unmount()
      expect(document.getElementById("edgeos-custom-css")).toBeNull()
      expect(ssrStyle.hasAttribute("media")).toBe(false)
    })

    it("lets a local scope own the only active custom CSS", () => {
      const ssrStyle = document.createElement("style")
      ssrStyle.id = "edgeos-tenant-custom-css"
      ssrStyle.textContent = "tenant"
      document.head.appendChild(ssrStyle)

      const flowCss = '[data-edgeos-part="checkout-card"] { color: red; }'
      const { unmount } = render(
        <ThemeProvider config={customCssConfig}>
          <ThemeProvider config={{ custom_css: flowCss }} scope="local">
            <span>checkout</span>
          </ThemeProvider>
        </ThemeProvider>,
      )
      const scope = screen.getByText("checkout").parentElement
      expect(scope?.querySelector("style")?.textContent).toContain(flowCss)
      expect(document.getElementById("edgeos-custom-css")).toBeNull()
      expect(ssrStyle.getAttribute("media")).toBe("not all")

      unmount()
      expect(ssrStyle.hasAttribute("media")).toBe(false)
    })

    it("renders custom CSS inside the local scope only when enabled", () => {
      const scope = renderLocalTheme(customCssConfig, "checkout")
      expect(scope?.querySelector("style")?.textContent).toBe(
        customCssConfig.custom_css,
      )
      expect(document.getElementById("edgeos-custom-css")).toBeNull()

      const disabled = renderLocalTheme(
        { ...customCssConfig, custom_css_enabled: false },
        "disabled checkout",
      )
      expect(disabled?.querySelector("style")).toBeNull()
    })
  })

  describe("live preview", () => {
    const STUDIO_ORIGIN = "http://localhost:5173"

    function postPreview(theme: ThemeConfig | null) {
      act(() => {
        window.dispatchEvent(
          new MessageEvent("message", {
            data: { type: THEME_PREVIEW_MESSAGE_TYPE, theme },
            origin: STUDIO_ORIGIN,
            source: window,
          }),
        )
      })
    }

    function addSsrTenantTheme() {
      const ssrStyle = document.createElement("style")
      ssrStyle.id = "edgeos-tenant-theme"
      ssrStyle.textContent = ":root:root{--primary:#111111}"
      document.head.appendChild(ssrStyle)
      return ssrStyle
    }

    beforeEach(() => {
      window.history.replaceState(null, "", "/portal?studio_preview=1")
      // jsdom only accepts a real Window as a MessageEvent source, so the
      // studio "opener" is this window itself.
      Object.defineProperty(window, "opener", {
        value: window,
        configurable: true,
      })
    })

    afterEach(() => {
      Object.defineProperty(window, "opener", {
        value: null,
        configurable: true,
      })
      window.history.replaceState(null, "", "/")
    })

    it("replaces the published tenant theme and mutes its SSR style", () => {
      tenantState.theme = {
        colors: { primary_color: "#111111" },
        shape: { card_style: "brutalist" },
      }
      const ssrStyle = addSsrTenantTheme()
      const root = document.documentElement

      render(
        <ThemeProvider>
          <span>Portal</span>
        </ThemeProvider>,
      )
      expect(root.style.getPropertyValue("--primary")).toBe("#111111")
      expect(root.getAttribute("data-card-style")).toBe("brutalist")
      expect(ssrStyle.hasAttribute("media")).toBe(false)

      // The studio cleared the primary colour and reset the card style: the
      // published values must not show through underneath the preview.
      postPreview({ shape: { density: "airy" } })

      expect(root.style.getPropertyValue("--primary")).toBe("")
      expect(root.hasAttribute("data-card-style")).toBe(false)
      expect(root.getAttribute("data-density")).toBe("airy")
      expect(ssrStyle.getAttribute("media")).toBe("not all")

      // Ending the preview brings back the published theme and the SSR tag.
      postPreview(null)

      expect(root.style.getPropertyValue("--primary")).toBe("#111111")
      expect(root.getAttribute("data-card-style")).toBe("brutalist")
      expect(ssrStyle.hasAttribute("media")).toBe(false)
    })

    it("restores the SSR tenant theme when the provider unmounts", () => {
      const ssrStyle = addSsrTenantTheme()
      ssrStyle.setAttribute("media", "screen")

      const { unmount } = render(
        <ThemeProvider>
          <span>Portal</span>
        </ThemeProvider>,
      )
      postPreview({ colors: { primary_color: "#00ff00" } })
      expect(ssrStyle.getAttribute("media")).toBe("not all")

      unmount()
      expect(ssrStyle.getAttribute("media")).toBe("screen")
    })

    it("does not bring back preset tokens a preview suppresses with null", () => {
      render(
        <ThemeProvider>
          <span>Portal</span>
        </ThemeProvider>,
      )
      postPreview({
        preset: "midnight_neon",
        colors: { primary_color: null },
      } as unknown as ThemeConfig)

      expect(document.documentElement.style.getPropertyValue("--primary")).toBe(
        "",
      )
    })
  })
})
