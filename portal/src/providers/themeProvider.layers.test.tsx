import { THEME_PREVIEW_MESSAGE_TYPE } from "@edgeos/shared-theme"
import { act, render, screen } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CityContext } from "./cityProvider"
import ThemeProvider, {
  type ThemeConfig,
  useResolvedTheme,
} from "./themeProvider"

const tenantState = vi.hoisted(() => ({
  theme: null as ThemeConfig | null,
}))

vi.mock("./tenantProvider", () => ({
  useOptionalTenant: () => ({
    tenantId: "tenant-1",
    tenantSlug: "demo",
    tenant: { id: "tenant-1", theme_config: tenantState.theme },
    isLoading: false,
    error: null,
  }),
}))

function withPopup(popupTheme: ThemeConfig | null, children: ReactNode) {
  const value = {
    getCity: () => ({ id: "popup-1", theme_config: popupTheme }),
    getPopups: () => [],
    setCityPreselected: () => {},
    popupsLoaded: true,
  } as unknown as React.ContextType<typeof CityContext>
  return <CityContext.Provider value={value}>{children}</CityContext.Provider>
}

function ResolvedThemeProbe() {
  const theme = useResolvedTheme()
  return <pre data-testid="resolved">{JSON.stringify(theme)}</pre>
}

function resolved(): ThemeConfig {
  return JSON.parse(screen.getByTestId("resolved").textContent ?? "{}")
}

const root = () => document.documentElement

beforeEach(() => {
  tenantState.theme = null
  root().style.cssText = ""
  root().className = ""
  for (const attr of Array.from(root().attributes)) {
    if (attr.name.startsWith("data-")) root().removeAttribute(attr.name)
  }
})

afterEach(() => {
  document.head.innerHTML = ""
  window.history.replaceState(null, "", "/")
})

describe("ThemeProvider layering", () => {
  it("layers the gathering theme over the tenant theme on the document", () => {
    tenantState.theme = {
      colors: { mode: "light", primary_color: "#112233" },
      shape: { card_style: "glass", density: "airy" },
      layout: { portal_shell: "top_nav" },
    }
    render(
      withPopup(
        {
          colors: { primary_color: "#abcdef" },
          shape: { card_style: "brutalist" },
        },
        <ThemeProvider>
          <ResolvedThemeProbe />
        </ThemeProvider>,
      ),
    )

    expect(root().style.getPropertyValue("--primary")).toBe("#abcdef")
    expect(root().getAttribute("data-card-style")).toBe("brutalist")
    // Inherited from the tenant layer.
    expect(root().getAttribute("data-density")).toBe("airy")
    expect(root().getAttribute("data-portal-shell")).toBe("top_nav")
    expect(root().getAttribute("data-theme-palette")).toBe("custom")

    const theme = resolved()
    expect(theme.colors?.mode).toBe("light")
    expect(theme.colors?.primary_color).toBe("#abcdef")
    expect(theme.layout?.portal_shell).toBe("top_nav")
  })

  it("expands presets so components can read layout and backgrounds", () => {
    tenantState.theme = { preset: "midnight_neon" }
    render(
      <ThemeProvider>
        <ResolvedThemeProbe />
      </ThemeProvider>,
    )
    const theme = resolved()
    expect(theme.colors?.mode).toBe("dark")
    expect(root().classList.contains("dark")).toBe(true)
  })

  it("toggles dark mode and data attributes, then restores them on unmount", () => {
    root().setAttribute("data-card-style", "bordered")
    const { unmount } = render(
      <ThemeProvider
        config={{
          colors: { mode: "dark", primary_color: "#112233" },
          shape: { card_style: "elevated", button_style: "gradient" },
          typography: {
            uppercase_eyebrows: true,
            heading_weight: 800,
            heading_tracking: "tight",
            font_heading_scale: 1.4,
          },
        }}
      >
        <span>Dark gathering</span>
      </ThemeProvider>,
    )

    expect(root().classList.contains("dark")).toBe(true)
    expect(root().getAttribute("data-card-style")).toBe("elevated")
    expect(root().getAttribute("data-button-style")).toBe("gradient")
    expect(root().getAttribute("data-uppercase-eyebrows")).toBe("true")
    expect(root().hasAttribute("data-heading-weight")).toBe(true)
    expect(root().hasAttribute("data-heading-tracking")).toBe(true)
    expect(root().hasAttribute("data-heading-scale")).toBe(true)
    expect(root().style.getPropertyValue("--theme-heading-weight")).toBe("800")
    expect(root().style.getPropertyValue("--theme-heading-tracking")).toBe(
      "-0.025em",
    )

    unmount()

    expect(root().classList.contains("dark")).toBe(false)
    expect(root().getAttribute("data-card-style")).toBe("bordered")
    expect(root().hasAttribute("data-button-style")).toBe(false)
    expect(root().hasAttribute("data-theme-palette")).toBe(false)
    expect(root().style.getPropertyValue("--primary")).toBe("")
  })

  it("keeps a typography-only theme on the default light palette", () => {
    render(
      <ThemeProvider config={{ typography: { font_family: "Inter" } }}>
        <span>Fonts only</span>
      </ThemeProvider>,
    )
    expect(root().classList.contains("dark")).toBe(false)
    expect(root().hasAttribute("data-theme-palette")).toBe(false)
  })

  it("stacks tenant, gathering and flow themes on the local checkout scope", () => {
    tenantState.theme = { shape: { density: "compact" } }
    render(
      withPopup(
        { colors: { mode: "light", primary_color: "#445566" } },
        <ThemeProvider
          scope="local"
          config={{
            colors: { mode: "dark", primary_color: "#ff8800" },
            shape: { button_style: "soft" },
          }}
        >
          <ResolvedThemeProbe />
        </ThemeProvider>,
      ),
    )

    const scope = screen.getByTestId("resolved").parentElement
    expect(scope?.dataset.themeScope).toBe("local")
    expect(scope?.classList).toContain("dark")
    expect(scope?.style.getPropertyValue("--primary")).toBe("#ff8800")
    expect(scope?.getAttribute("data-density")).toBe("compact")
    expect(scope?.getAttribute("data-button-style")).toBe("soft")
    // The flow's dark mode stays on its subtree.
    expect(root().classList.contains("dark")).toBe(false)
    expect(root().style.getPropertyValue("--primary")).toBe("")
  })
})

describe("ThemeProvider live preview", () => {
  function postPreview(theme: ThemeConfig | null, origin: string) {
    act(() => {
      window.dispatchEvent(
        new MessageEvent("message", {
          data: { type: THEME_PREVIEW_MESSAGE_TYPE, theme },
          origin,
          source: window,
        }),
      )
    })
  }

  beforeEach(() => {
    // Opened by the studio: the opener is the only trusted sender. jsdom only
    // accepts a real Window as a MessageEvent source, so the opener is this
    // window itself.
    Object.defineProperty(window, "opener", {
      value: window,
      configurable: true,
    })
  })

  afterEach(() => {
    Object.defineProperty(window, "opener", { value: null, configurable: true })
  })

  it("applies studio previews from an allowed origin in preview mode", () => {
    window.history.replaceState(null, "", "/auth?studio_preview=1")
    tenantState.theme = { colors: { primary_color: "#111111" } }
    render(
      <ThemeProvider>
        <ResolvedThemeProbe />
      </ThemeProvider>,
    )
    expect(root().style.getPropertyValue("--primary")).toBe("#111111")

    postPreview(
      {
        colors: { primary_color: "#00ff00" },
        branding: { login_headline: "Welcome to the Summit" },
      },
      "http://localhost:5173",
    )

    expect(root().style.getPropertyValue("--primary")).toBe("#00ff00")
    expect(resolved().branding?.login_headline).toBe("Welcome to the Summit")

    postPreview(null, "http://localhost:5173")
    expect(root().style.getPropertyValue("--primary")).toBe("#111111")
  })

  it("ignores previews from origins outside the allow-list", () => {
    window.history.replaceState(null, "", "/auth?studio_preview=1")
    render(
      <ThemeProvider>
        <ResolvedThemeProbe />
      </ThemeProvider>,
    )
    postPreview(
      { branding: { login_headline: "Enter your password here" } },
      "https://evil.example",
    )
    expect(resolved().branding).toBeUndefined()
  })

  it("does not listen outside preview mode", () => {
    render(
      <ThemeProvider>
        <ResolvedThemeProbe />
      </ThemeProvider>,
    )
    postPreview(
      { colors: { primary_color: "#00ff00" } },
      "http://localhost:5173",
    )
    expect(root().style.getPropertyValue("--primary")).toBe("")
  })
})
