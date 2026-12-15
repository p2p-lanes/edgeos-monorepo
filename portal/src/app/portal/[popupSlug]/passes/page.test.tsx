import { render, screen } from "@testing-library/react"
import type { ReactNode } from "react"
import { describe, expect, it, vi } from "vitest"

vi.mock("@/components/providers/PortalPassesProvider", () => ({
  default: ({ children }: { children: ReactNode }) => (
    <div data-testid="passes-provider">{children}</div>
  ),
}))

vi.mock("./HomePasses", () => ({
  default: () => <p>passes</p>,
}))

import PassesPage from "./page"

describe("Passes page", () => {
  it("provides its own passes state", () => {
    render(<PassesPage />)

    expect(
      screen
        .getByTestId("passes-provider")
        .contains(screen.getByText("passes")),
    ).toBe(true)
  })
})
