import { type QueryClient, useQueryClient } from "@tanstack/react-query"
import { act, cleanup, render } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError } from "@/client"
import { readSessionToken, rememberRequestToken } from "@/lib/auth-session"

const storedToken = () => localStorage.getItem("token")

import QueryProvider from "./queryProvider"

let client: QueryClient
const location = { reload: vi.fn(), assign: vi.fn(), replace: vi.fn() }

function ClientProbe() {
  client = useQueryClient()
  return null
}

function renderProvider(path: string) {
  const url = new URL(path, "http://portal.test")
  vi.stubGlobal("location", {
    ...location,
    pathname: url.pathname,
    search: url.search,
    hash: url.hash,
  })
  // The page loads with whatever token is stored now.
  readSessionToken()
  render(
    <QueryProvider>
      <ClientProbe />
    </QueryProvider>,
  )
}

function noNavigation() {
  expect(location.reload).not.toHaveBeenCalled()
  expect(location.assign).not.toHaveBeenCalled()
  expect(location.replace).not.toHaveBeenCalled()
}

/** What the browser does in this tab when another tab writes the token. */
function anotherTabWrites(newValue: string | null) {
  const oldValue = storedToken()
  if (newValue === null) localStorage.removeItem("token")
  else localStorage.setItem("token", newValue)
  act(() => {
    window.dispatchEvent(
      new StorageEvent("storage", { key: "token", oldValue, newValue }),
    )
  })
}

function unauthorized(sentWith: string | null) {
  const request = { method: "GET" as const, url: "/humans/me" }
  rememberRequestToken(request, sentWith)
  return new ApiError(
    request,
    { url: "/humans/me", ok: false, status: 401, statusText: "", body: {} },
    "Unauthorized",
  )
}

async function failWith(error: ApiError) {
  await act(async () => {
    await client
      .fetchQuery({
        queryKey: ["fails"],
        queryFn: async () => {
          throw error
        },
      })
      .catch(() => {})
  })
}

beforeEach(() => {
  localStorage.clear()
  for (const fn of Object.values(location)) fn.mockClear()
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("QueryProvider when another tab changes the token", () => {
  it("sends a private page to login when the other tab signs out", () => {
    localStorage.setItem("token", "a")
    renderProvider("/portal/gathering/passes?tab=mine")

    anotherTabWrites(null)

    expect(location.assign).toHaveBeenCalledWith(
      "/auth?redirect=%2Fportal%2Fgathering%2Fpasses%3Ftab%3Dmine",
    )
    expect(location.reload).not.toHaveBeenCalled()
  })

  it.each([
    "/checkout/gathering/main",
    // A custom domain serves its checkout and thank-you page at these.
    "/",
    "/thank-you",
    "/u/token",
    "/gathering/calendar",
    "/coming-soon",
  ])("reloads public page %s when the other tab signs out", (path) => {
    localStorage.setItem("token", "a")
    renderProvider(path)

    anotherTabWrites(null)

    expect(location.reload).toHaveBeenCalledOnce()
    expect(location.assign).not.toHaveBeenCalled()
  })

  it.each([
    "/portal/gathering",
    "/checkout/gathering/main",
  ])("reloads %s when someone else signs in there", (path) => {
    localStorage.setItem("token", "a")
    renderProvider(path)

    anotherTabWrites("b")

    expect(location.reload).toHaveBeenCalledOnce()
    expect(location.assign).not.toHaveBeenCalled()
  })

  it("does nothing when the other tab signs in from anonymous", () => {
    renderProvider("/checkout/gathering/main")

    anotherTabWrites("b")

    noNavigation()
  })

  it("ignores unchanged tokens and other keys", () => {
    localStorage.setItem("token", "a")
    renderProvider("/portal/gathering")

    act(() => {
      window.dispatchEvent(
        new StorageEvent("storage", {
          key: "token",
          oldValue: "a",
          newValue: "a",
        }),
      )
      window.dispatchEvent(
        new StorageEvent("storage", { key: "language", newValue: "es" }),
      )
    })

    noNavigation()
  })
})

describe("QueryProvider 401 handling", () => {
  it("ignores a late 401 for a request sent with an older token", async () => {
    localStorage.setItem("token", "b")
    renderProvider("/checkout/gathering/main")

    await failWith(unauthorized("a"))

    expect(storedToken()).toBe("b")
    noNavigation()
  })

  it("ignores a 401 for a request sent without a token", async () => {
    localStorage.setItem("token", "b")
    renderProvider("/portal/gathering")

    await failWith(unauthorized(null))

    expect(storedToken()).toBe("b")
    noNavigation()
  })

  it("keeps a token another tab stored when this page's session gets a 401", async () => {
    localStorage.setItem("token", "a")
    renderProvider("/checkout/gathering/main")
    localStorage.setItem("token", "b")

    await failWith(unauthorized("a"))

    expect(storedToken()).toBe("b")
    expect(location.reload).toHaveBeenCalledOnce()
  })

  it("signs out and reloads on a current-session 401 on a public route", async () => {
    localStorage.setItem("token", "a")
    renderProvider("/checkout/gathering/main")

    await failWith(unauthorized("a"))

    expect(storedToken()).toBeNull()
    expect(location.reload).toHaveBeenCalledOnce()
    expect(location.replace).not.toHaveBeenCalled()
  })

  it("signs out and goes to login on a current-session 401 on a private route", async () => {
    localStorage.setItem("token", "a")
    renderProvider("/portal/gathering")

    await failWith(unauthorized("a"))

    expect(storedToken()).toBeNull()
    expect(location.replace).toHaveBeenCalledWith(
      "/auth?redirect=%2Fportal%2Fgathering",
    )
    expect(location.reload).not.toHaveBeenCalled()
  })

  it("does not navigate again once signed out", async () => {
    renderProvider("/checkout/gathering/main")

    // After the reload every request is anonymous.
    await failWith(unauthorized(null))

    noNavigation()
  })
})
