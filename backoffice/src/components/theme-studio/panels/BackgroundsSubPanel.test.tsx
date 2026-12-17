import type { SurfaceBackground, ThemeConfig } from "@edgeos/shared-theme"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { useState } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { BackgroundsSubPanel } from "./BackgroundsSubPanel"

vi.mock("@/components/ui/image-upload", () => ({ ImageUpload: () => null }))

afterEach(cleanup)

function Harness({ portal }: { portal?: SurfaceBackground }) {
  const [draft, setDraft] = useState<ThemeConfig>({ backgrounds: { portal } })
  return (
    <BackgroundsSubPanel
      draft={draft}
      effective={draft}
      inherited={null}
      onChange={setDraft}
      scope={{
        key: "tenant:t1",
        kind: "tenant",
        id: "t1",
        label: "Organization Defaults",
      }}
    />
  )
}

function expectReadableScrim() {
  expect(screen.getByDisplayValue("#000000")).toBeTruthy()
  expect(screen.getByRole("slider", { name: "Scrim Opacity" })).toHaveProperty(
    "value",
    "45",
  )
  expect(
    screen
      .getByRole("switch", { name: "Edge Vignette" })
      .getAttribute("aria-checked"),
  ).toBe("true")
  expect(screen.queryByText("Improve readability")).toBeNull()
}

describe("BackgroundsSubPanel", () => {
  it("defaults new media to a black 45% scrim with a vignette", () => {
    render(<Harness />)
    fireEvent.click(screen.getByRole("button", { name: "Media" }))
    expectReadableScrim()
  })

  it("preserves explicit zero opacity until the organizer improves readability", () => {
    const url = "https://example.com/photo.jpg"
    render(
      <Harness
        portal={{
          type: "media",
          media_url: url,
          overlay_color: "#ffffff",
          overlay_opacity: 0,
          overlay_vignette: false,
        }}
      />,
    )
    fireEvent.click(screen.getByRole("button", { name: "Media" }))
    fireEvent.click(screen.getByRole("button", { name: "Improve readability" }))
    expectReadableScrim()
    expect(screen.getByDisplayValue(url)).toBeTruthy()
  })
})
