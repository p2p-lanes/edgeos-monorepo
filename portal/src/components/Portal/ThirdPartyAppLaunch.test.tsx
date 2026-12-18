import { cleanup, render, screen, waitFor } from "@testing-library/react"
import { StrictMode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError } from "@/client"
import { handleStorageChange, rememberRequestToken } from "@/lib/auth-session"
import { ThirdPartyAppLaunch } from "./ThirdPartyAppLaunch"

const mocks = vi.hoisted(() => ({
  launch: vi.fn(),
  issue: vi.fn(),
  query:
    "state=abcdefghijklmnop&code_challenge=abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG&code_challenge_method=S256",
}))
vi.mock("@/client", async (original) => ({
  ...(await original<typeof import("@/client")>()),
  ThirdPartySsoService: {
    getSsoLaunch: mocks.launch,
    createSsoCode: mocks.issue,
  },
}))
vi.mock("next/navigation", () => ({
  useParams: () => ({ popupSlug: "test-popup", appId: "test-app" }),
  useSearchParams: () => new URLSearchParams(mocks.query),
}))
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (_: string, options: { defaultValue: string }) => options.defaultValue,
  }),
}))
vi.mock("next/link", () => ({
  default: ({
    href,
    children,
  }: {
    href: string
    children: React.ReactNode
  }) => <a href={href}>{children}</a>,
}))

beforeEach(() => {
  vi.clearAllMocks()
  mocks.launch.mockRejectedValue(new Error("Unavailable"))
  mocks.issue.mockRejectedValue(new Error("Invalid transaction"))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("third-party app launch", () => {
  it("only loads launch metadata and shows a recoverable error", async () => {
    render(<ThirdPartyAppLaunch />)
    await screen.findByRole("heading", { name: "Could not open the app" })
    expect(mocks.launch).toHaveBeenCalledWith({
      slug: "test-popup",
      appId: "test-app",
    })
    expect(mocks.issue).not.toHaveBeenCalled()
    expect(
      screen.getByRole("link", { name: "Back to home" }).getAttribute("href"),
    ).toBe("/portal/test-popup")
  })
  it("passes state and PKCE to the authenticated code endpoint", async () => {
    render(<ThirdPartyAppLaunch authorize />)
    await screen.findByRole("heading", { name: "Could not open the app" })
    expect(mocks.issue).toHaveBeenCalledWith({
      slug: "test-popup",
      appId: "test-app",
      requestBody: {
        state: "abcdefghijklmnop",
        code_challenge: "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG",
        code_challenge_method: "S256",
      },
    })
    expect(mocks.launch).not.toHaveBeenCalled()
  })
  it("does not duplicate the issuance POST under StrictMode", async () => {
    render(
      <StrictMode>
        <ThirdPartyAppLaunch authorize />
      </StrictMode>,
    )
    await waitFor(() => expect(mocks.issue).toHaveBeenCalledTimes(1))
    await screen.findByRole("heading", { name: "Could not open the app" })
    expect(mocks.issue).toHaveBeenCalledTimes(1)
  })
  it.each([
    ["keeps a newer session on a late 401 from an older one", "a", "b"],
    ["signs out the current session on its own 401", "b", null],
  ])("%s", async (_, sentWith, expectedToken) => {
    const reload = vi.fn()
    vi.stubGlobal("location", { ...window.location, reload })
    localStorage.setItem("token", "b")
    const request = { method: "GET" as const, url: "/sso" }
    rememberRequestToken(request, sentWith)
    mocks.launch.mockRejectedValue(
      new ApiError(
        request,
        { url: "/sso", ok: false, status: 401, statusText: "", body: {} },
        "Unauthorized",
      ),
    )

    render(<ThirdPartyAppLaunch />)

    await waitFor(() => expect(reload).toHaveBeenCalledOnce())
    expect(localStorage.getItem("token")).toBe(expectedToken)
  })
  it.each([
    ["after its storage event", true],
    ["before its storage event arrives", false],
  ])("does not follow a launch that resolves after someone else signed in (%s)", async (_, deliver) => {
    // Regression: a redirect obtained for the previous person was followed
    // after another tab had signed in someone else.
    const replace = vi.fn()
    const reload = vi.fn()
    vi.stubGlobal("location", { ...window.location, replace, reload })
    localStorage.setItem("token", "a")
    let resolveLaunch!: (app: { start_url: string }) => void
    mocks.launch.mockReturnValue(
      new Promise((resolve) => {
        resolveLaunch = resolve
      }),
    )
    render(<ThirdPartyAppLaunch />)
    await waitFor(() => expect(mocks.launch).toHaveBeenCalled())

    localStorage.setItem("token", "b")
    if (deliver) {
      handleStorageChange(
        new StorageEvent("storage", {
          key: "token",
          oldValue: "a",
          newValue: "b",
        }),
      )
    }
    resolveLaunch({ start_url: "https://app.example.test/start" })

    await waitFor(() => expect(reload).toHaveBeenCalledOnce())
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(replace).not.toHaveBeenCalled()
    expect(localStorage.getItem("token")).toBe("b")
  })

  it("follows the launch while the same person is signed in", async () => {
    const replace = vi.fn()
    vi.stubGlobal("location", { ...window.location, replace })
    localStorage.setItem("token", "a")
    mocks.launch.mockResolvedValue({
      start_url: "https://app.example.test/start",
    })

    render(<ThirdPartyAppLaunch />)

    await waitFor(() => expect(replace).toHaveBeenCalledOnce())
    expect(replace.mock.calls[0][0]).toMatch(
      /^https:\/\/app\.example\.test\/start\?/,
    )
  })
})
