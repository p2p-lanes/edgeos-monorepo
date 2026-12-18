import {
  type QueryClient,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { act, cleanup, render, screen } from "@testing-library/react"
import { useEffect, useRef } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError } from "@/client"
import {
  dispatchAuthChange,
  useIsAuthenticated,
} from "@/hooks/useIsAuthenticated"
import { readAuthToken, rememberRequestToken } from "@/lib/auth-session"
import QueryProvider from "./queryProvider"

/** Lets a response arrive after React Query has notified its readers. */
const network = () => new Promise((resolve) => setTimeout(resolve, 20))

const api = {
  // Stands in for the person endpoint: answers for whoever the token is.
  profile: vi.fn(async () => {
    const name = `person-${readAuthToken()}`
    await network()
    return { name }
  }),
  popups: vi.fn(async () => {
    await network()
    return ["gathering"]
  }),
  release: vi.fn(),
  joinGroup: vi.fn(),
  checkoutMounts: vi.fn(),
}

let client: QueryClient

function ClientProbe() {
  client = useQueryClient()
  return null
}

/** Models the checkout: actions guarded by refs to run once per mount. */
function Checkout() {
  const isAuthenticated = useIsAuthenticated()
  const { data: profile } = useQuery({
    queryKey: ["profile", "current"],
    queryFn: api.profile,
    enabled: isAuthenticated,
  })
  const hasFiredRelease = useRef(false)
  const hasJoinedGroup = useRef(false)

  useEffect(() => {
    api.checkoutMounts()
  }, [])
  useEffect(() => {
    if (!profile || hasFiredRelease.current) return
    hasFiredRelease.current = true
    api.release(profile.name)
  }, [profile])
  useEffect(() => {
    if (!profile || hasJoinedGroup.current) return
    hasJoinedGroup.current = true
    api.joinGroup(profile.name)
  }, [profile])

  return <p>{profile ? profile.name : "signed-out"}</p>
}

/**
 * Models the group/invite pages: a loader until public data has loaded. Like
 * `CityProvider`, it also re-renders when the auth state changes.
 */
function Page() {
  useIsAuthenticated()
  const { isFetched } = useQuery({
    queryKey: ["popups", "public"],
    queryFn: api.popups,
  })
  if (!isFetched) return <p>loading</p>
  return <Checkout />
}

async function renderPortal() {
  render(
    <QueryProvider>
      <ClientProbe />
      <Page />
    </QueryProvider>,
  )
  const token = readAuthToken()
  await screen.findByText(token ? `person-${token}` : "signed-out")
}

/** A cached query nobody renders, e.g. payments from an earlier screen. */
function seedOffscreenData() {
  client.setQueryData(["payments"], ["previous-person-payment"])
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

function tokenChangedInAnotherTab(newValue: string | null) {
  const oldValue = readAuthToken()
  if (newValue === null) localStorage.removeItem("token")
  else localStorage.setItem("token", newValue)
  window.dispatchEvent(
    new StorageEvent("storage", { key: "token", oldValue, newValue }),
  )
}

beforeEach(() => {
  localStorage.clear()
  window.history.replaceState(null, "", "/checkout/gathering")
  for (const fn of Object.values(api)) fn.mockClear()
})

afterEach(cleanup)

describe("QueryProvider when the signed-in person changes", () => {
  it("drops the previous person's data when the token is removed in this tab", async () => {
    localStorage.setItem("token", "a")
    await renderPortal()
    seedOffscreenData()

    // What checkout "Change email" does.
    act(() => {
      localStorage.removeItem("token")
      dispatchAuthChange()
    })

    await screen.findByText("signed-out")
    expect(client.getQueryData(["profile", "current"])).toBeUndefined()
    expect(client.getQueryData(["payments"])).toBeUndefined()
    // Public data stays on screen: no loader, no remount.
    expect(client.getQueryData(["popups", "public"])).toEqual(["gathering"])
    expect(screen.queryByText("loading")).toBeNull()
    expect(api.checkoutMounts).toHaveBeenCalledOnce()
  })

  it("refetches for the new person when another token replaces it, without remounting", async () => {
    localStorage.setItem("token", "a")
    await renderPortal()
    seedOffscreenData()

    // What inline verification does when a token was already stored.
    act(() => {
      localStorage.setItem("token", "b")
      dispatchAuthChange()
    })

    await screen.findByText("person-b")
    expect(client.getQueryData(["payments"])).toBeUndefined()
    expect(screen.queryByText("loading")).toBeNull()
    expect(api.checkoutMounts).toHaveBeenCalledOnce()
    // The mount-time actions ran once, for the first person only.
    expect(api.release.mock.calls).toEqual([["person-a"]])
    expect(api.joinGroup.mock.calls).toEqual([["person-a"]])
  })

  it("keeps the cache when someone signs in from anonymous", async () => {
    await renderPortal()
    client.setQueryData(["popups", "detail"], { name: "gathering" })

    act(() => {
      localStorage.setItem("token", "b")
      dispatchAuthChange()
    })

    await screen.findByText("person-b")
    expect(client.getQueryData(["popups", "detail"])).toEqual({
      name: "gathering",
    })
    expect(api.popups).toHaveBeenCalledOnce()
    expect(api.checkoutMounts).toHaveBeenCalledOnce()
  })

  it("resets this tab when another tab signs in as someone else", async () => {
    localStorage.setItem("token", "a")
    await renderPortal()
    seedOffscreenData()

    act(() => tokenChangedInAnotherTab("b"))

    await screen.findByText("person-b")
    expect(client.getQueryData(["payments"])).toBeUndefined()
    expect(api.checkoutMounts).toHaveBeenCalledOnce()
    expect(api.release).toHaveBeenCalledOnce()
    expect(api.joinGroup).toHaveBeenCalledOnce()
  })

  it("drops this tab's personal data when another tab signs out", async () => {
    localStorage.setItem("token", "a")
    await renderPortal()
    seedOffscreenData()

    act(() => tokenChangedInAnotherTab(null))

    await screen.findByText("signed-out")
    expect(client.getQueryData(["payments"])).toBeUndefined()
    expect(api.checkoutMounts).toHaveBeenCalledOnce()
  })

  it("ignores a storage event that leaves the token unchanged", async () => {
    localStorage.setItem("token", "a")
    await renderPortal()
    seedOffscreenData()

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

    expect(client.getQueryData(["payments"])).toEqual([
      "previous-person-payment",
    ])
    expect(api.profile).toHaveBeenCalledOnce()
  })
})

describe("QueryProvider 401 handling", () => {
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

  it("ignores a late 401 for a request sent with an older token", async () => {
    localStorage.setItem("token", "b")
    await renderPortal()
    seedOffscreenData()

    await failWith(unauthorized("a"))

    expect(readAuthToken()).toBe("b")
    expect(screen.getByText("person-b")).toBeTruthy()
    expect(client.getQueryData(["payments"])).toEqual([
      "previous-person-payment",
    ])
  })

  it("ignores a 401 for a request sent without a token", async () => {
    localStorage.setItem("token", "b")
    await renderPortal()
    seedOffscreenData()

    await failWith(unauthorized(null))

    expect(readAuthToken()).toBe("b")
    expect(client.getQueryData(["payments"])).toEqual([
      "previous-person-payment",
    ])
  })

  it("signs out and drops cached data on a current-session 401 on a public route", async () => {
    localStorage.setItem("token", "a")
    await renderPortal()
    seedOffscreenData()

    await failWith(unauthorized("a"))

    await screen.findByText("signed-out")
    expect(readAuthToken()).toBeNull()
    expect(client.getQueryData(["profile", "current"])).toBeUndefined()
    expect(client.getQueryData(["payments"])).toBeUndefined()
    expect(window.location.pathname).toBe("/checkout/gathering")
    expect(api.checkoutMounts).toHaveBeenCalledOnce()
  })
})
