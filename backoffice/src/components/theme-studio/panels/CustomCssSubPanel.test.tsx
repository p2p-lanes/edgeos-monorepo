import {
  EDGEOS_CSS_HOOKS,
  MAX_CUSTOM_CSS_BYTES,
  type ThemeConfig,
} from "@edgeos/shared-theme"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { useState } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { InstantPreviewCanvas } from "../preview/InstantPreviewCanvas"
import { computeEffectiveTheme } from "../themeHelpers"
import { CustomCssSubPanel } from "./CustomCssSubPanel"

const mockToastError = vi.fn()
const mockToastSuccess = vi.fn()

vi.mock("sonner", () => ({
  toast: {
    error: (...args: unknown[]) => mockToastError(...args),
    success: (...args: unknown[]) => mockToastSuccess(...args),
  },
}))

vi.mock("@monaco-editor/react", () => ({
  default: (props: { value?: string; onChange?: (value?: string) => void }) => (
    <textarea
      aria-label="Custom CSS editor"
      value={props.value ?? ""}
      onChange={(e) => props.onChange?.(e.target.value)}
    />
  ),
}))

afterEach(cleanup)
beforeEach(() => {
  vi.clearAllMocks()
})

function Harness({ initialDraft = {} }: { initialDraft?: ThemeConfig }) {
  const [draft, setDraft] = useState<ThemeConfig>(initialDraft)
  const effective = computeEffectiveTheme(null, draft)
  return (
    <CustomCssSubPanel
      draft={draft}
      effective={effective}
      inherited={null}
      onChange={(updater) => setDraft((prev) => updater(prev))}
      scope={{
        key: "tenant:t1",
        kind: "tenant",
        id: "t1",
        label: "Organization Defaults",
      }}
    />
  )
}

describe("CustomCssSubPanel", () => {
  it("edits CSS, updates char counter, shows sanitizer warnings, and toggles kill-switch", () => {
    render(<Harness />)

    const editor = screen.getByLabelText("Custom CSS editor")
    fireEvent.change(editor, {
      target: {
        value:
          '@import url("https://evil.example/a.css"); [data-edgeos-part="card"] { opacity: 0.9; }',
      },
    })

    expect(
      screen.getByTestId("custom-css-sanitizer-warnings"),
    ).toHaveTextContent("Removed @import rule")
    expect(screen.getByTestId("custom-css-char-counter")).toHaveTextContent(
      `/ ${MAX_CUSTOM_CSS_BYTES.toLocaleString()} bytes`,
    )

    const toggle = screen.getByRole("switch", { name: "Enable Custom CSS" })
    expect(toggle).toHaveAttribute("aria-checked", "true")
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute("aria-checked", "false")
  })

  it("inserts starter snippets and stable CSS hook templates", () => {
    render(<Harness />)

    fireEvent.click(screen.getByText("Neon Glow Cards"))
    const editor = screen.getByLabelText(
      "Custom CSS editor",
    ) as HTMLTextAreaElement
    expect(editor.value).toContain('[data-edgeos-part="card"]')

    fireEvent.click(
      screen.getByRole("button", {
        name: new RegExp(`Stable CSS Hooks \\(${EDGEOS_CSS_HOOKS.length}\\)`),
      }),
    )
    fireEvent.click(
      screen.getByRole("button", {
        name: 'Insert [data-edgeos-part="sidebar"]',
      }),
    )
    expect(editor.value).toContain('[data-edgeos-part="sidebar"] {')
  })

  it("rejects uploaded .css files larger than 50KB with a toast", async () => {
    render(<Harness />)

    const input = screen.getByTestId(
      "custom-css-file-input",
    ) as HTMLInputElement
    const bigFile = new File(
      ["a".repeat(MAX_CUSTOM_CSS_BYTES + 1)],
      "big.css",
      {
        type: "text/css",
      },
    )
    fireEvent.change(input, { target: { files: [bigFile] } })

    await waitFor(() => {
      expect(mockToastError).toHaveBeenCalledWith(
        expect.stringContaining("50KB"),
      )
    })
  })
})

describe("InstantPreviewCanvas — Custom CSS & data-edgeos-part hooks", () => {
  const eventInfo = {
    name: "Edge Esmeralda",
    tenantName: "Edge City",
  }

  it("injects scoped custom CSS with prefixed keyframes when enabled and hides it when kill-switch is off", () => {
    const { rerender, container } = render(
      <InstantPreviewCanvas
        effectiveTheme={{
          custom_css:
            '@keyframes glow { from { opacity: 0.8; } to { opacity: 1; } } [data-edgeos-part="card"] { box-shadow: none; animation: glow 2s ease infinite; }',
          custom_css_enabled: true,
        }}
        page="home"
        viewport="desktop"
        eventInfo={eventInfo}
      />,
    )

    const styleEl = screen.getByTestId("instant-preview-custom-css")
    expect(styleEl.textContent).toContain("@keyframes edgeos-stage-glow")
    expect(styleEl.textContent).not.toContain("@keyframes glow")
    expect(styleEl.textContent).toContain(
      "animation: edgeos-stage-glow 2s ease infinite",
    )
    expect(styleEl.textContent).toContain(
      '@scope ([data-testid="instant-preview-canvas"])',
    )
    expect(container.querySelector('[data-edgeos-part="sidebar"]')).toBeTruthy()
    expect(container.querySelector('[data-edgeos-part="main"]')).toBeTruthy()
    expect(
      container.querySelector('[data-edgeos-part="event-card"]'),
    ).toBeTruthy()
    expect(container.querySelector('[data-edgeos-part="card"]')).toBeTruthy()
    expect(
      container.querySelector('[data-edgeos-part="button-primary"]'),
    ).toBeTruthy()

    rerender(
      <InstantPreviewCanvas
        effectiveTheme={{
          custom_css: '[data-edgeos-part="card"] { box-shadow: none; }',
          custom_css_enabled: false,
        }}
        page="home"
        viewport="desktop"
        eventInfo={eventInfo}
      />,
    )

    expect(screen.queryByTestId("instant-preview-custom-css")).toBeNull()
  })

  it("renders sidebar and checkout Round 2 data-edgeos-part hooks", () => {
    const { container, rerender } = render(
      <InstantPreviewCanvas
        effectiveTheme={{}}
        page="home"
        viewport="desktop"
        eventInfo={eventInfo}
      />,
    )

    expect(
      container.querySelector('[data-edgeos-part="sidebar-header"]'),
    ).toBeTruthy()
    expect(
      container.querySelector('[data-edgeos-part="sidebar-footer"]'),
    ).toBeTruthy()

    rerender(
      <InstantPreviewCanvas
        effectiveTheme={{}}
        page="checkout"
        viewport="desktop"
        eventInfo={eventInfo}
      />,
    )

    expect(
      container.querySelector('[data-edgeos-part="checkout-step-pill"]'),
    ).toBeTruthy()
    expect(
      container.querySelector('[data-edgeos-part="checkout-step-header"]'),
    ).toBeTruthy()
    expect(
      container.querySelector('[data-edgeos-part="checkout-watermark"]'),
    ).toBeTruthy()
    expect(
      container.querySelector('[data-edgeos-part="checkout-cta"]'),
    ).toBeTruthy()
    expect(
      container.querySelector('[data-edgeos-part="checkout-back"]'),
    ).toBeTruthy()
  })

  it("picks logo_dark_url in PortalShellPreview when sidebar background is dark in light mode", () => {
    const { container } = render(
      <InstantPreviewCanvas
        effectiveTheme={{
          colors: {
            mode: "light",
            sidebar_background_color: "#111827",
          },
          branding: {
            logo_light_url: "https://example.com/logo-light.png",
            logo_dark_url: "https://example.com/logo-dark.png",
          },
        }}
        page="home"
        viewport="desktop"
        eventInfo={eventInfo}
      />,
    )

    const logoImg = container.querySelector(
      '[data-edgeos-part="sidebar-header"] img',
    ) as HTMLImageElement | null
    expect(logoImg?.getAttribute("src")).toBe(
      "https://example.com/logo-dark.png",
    )
  })
})
