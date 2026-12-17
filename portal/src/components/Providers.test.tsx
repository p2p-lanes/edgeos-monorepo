import { render, screen } from "@testing-library/react"
import type { ReactNode } from "react"
import { describe, expect, it, vi } from "vitest"

const { mocks, passThrough } = vi.hoisted(() => ({
  mocks: {
    resolvedAttendees: vi.fn(() => []),
    passesProvider: vi.fn(),
  },
  passThrough: ({ children }: { children: ReactNode }) => children,
}))

vi.mock("@/i18n/config", () => ({}))
vi.mock("@/components/HelpButton", () => ({ default: () => null }))
vi.mock("@/components/Sidebar/SidebarComponents", () => ({
  SidebarProvider: passThrough,
}))
vi.mock("@/components/ui/tooltip", () => ({ TooltipProvider: passThrough }))
vi.mock("@/providers/applicationProvider", () => ({ default: passThrough }))
vi.mock("@/providers/cityProvider", () => ({ default: passThrough }))
vi.mock("@/providers/discountProvider", () => ({ default: passThrough }))
vi.mock("@/providers/languageProvider", () => ({
  LanguageProvider: passThrough,
}))
vi.mock("@/providers/themeProvider", () => ({
  default: passThrough,
  useResolvedTheme: () => ({}),
}))
vi.mock("@/hooks/useResolvedAttendees", () => ({
  default: mocks.resolvedAttendees,
}))
vi.mock("@/providers/passesProvider", () => ({
  default: (props: { children: ReactNode }) => {
    mocks.passesProvider()
    return <>{props.children}</>
  },
}))

import Providers from "./Providers"

describe("Providers", () => {
  it("does not load passes state for every portal page", () => {
    render(
      <Providers>
        <p>page</p>
      </Providers>,
    )

    expect(screen.getByText("page")).toBeTruthy()
    expect(mocks.resolvedAttendees).not.toHaveBeenCalled()
    expect(mocks.passesProvider).not.toHaveBeenCalled()
  })
})
