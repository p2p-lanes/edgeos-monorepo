import type { ThemeConfig } from "@edgeos/shared-theme"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { useState } from "react"
import { afterEach, describe, expect, it } from "vitest"
import { LayoutSubPanel } from "./LayoutSubPanel"

afterEach(cleanup)

let latest: ThemeConfig = {}

function Harness({
  initial = {},
  inherited = {},
}: {
  initial?: ThemeConfig
  inherited?: ThemeConfig
}) {
  const [draft, setDraft] = useState<ThemeConfig>(initial)
  latest = draft
  const effective: ThemeConfig = {
    ...inherited,
    ...draft,
    layout: { ...inherited.layout, ...draft.layout },
  }
  return (
    <LayoutSubPanel
      draft={draft}
      effective={effective}
      inherited={inherited}
      onChange={setDraft}
      scope={{ key: "popup:p1", kind: "popup", id: "p1", label: "Gathering" }}
    />
  )
}

function pressed(name: RegExp) {
  return screen.getByRole("button", { name }).getAttribute("aria-pressed")
}

describe("LayoutSubPanel hero image", () => {
  it("defaults to Cover", () => {
    render(<Harness />)
    expect(pressed(/^Cover/)).toBe("true")
    expect(pressed(/^Fit/)).toBe("false")
    expect(pressed(/^Hide/)).toBe("false")
  })

  it("writes hero_image_fit to the layout layer", () => {
    render(<Harness initial={{ layout: { content_width: "wide" } }} />)
    fireEvent.click(screen.getByRole("button", { name: /^Fit/ }))
    expect(latest.layout).toEqual({
      content_width: "wide",
      hero_image_fit: "contain",
    })
    expect(pressed(/^Fit/)).toBe("true")

    fireEvent.click(screen.getByRole("button", { name: /^Hide/ }))
    expect(latest.layout?.hero_image_fit).toBe("hidden")
  })

  it("shows the inherited value and resets an override back to it", () => {
    render(
      <Harness
        inherited={{ layout: { hero_image_fit: "contain" } }}
        initial={{ layout: { hero_image_fit: "hidden" } }}
      />,
    )
    expect(pressed(/^Hide/)).toBe("true")
    fireEvent.click(screen.getByRole("button", { name: "Reset" }))
    expect(latest.layout?.hero_image_fit).toBeUndefined()
    expect(pressed(/^Fit/)).toBe("true")
    expect(screen.queryByRole("button", { name: "Reset" })).toBeNull()
  })
})
