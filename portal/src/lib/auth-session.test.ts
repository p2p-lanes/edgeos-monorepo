import { readdirSync, readFileSync, statSync } from "node:fs"
import path from "node:path"
import axios, { type AxiosRequestConfig } from "axios"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError, ApplicationsService, HumansService } from "@/client"
import "@/lib/api-client"
import { navigateBrowser } from "@/lib/browser-navigation"
import {
  clearAuthToken,
  handlePageShow,
  handleStorageChange,
  isCurrentSessionUnauthorized,
  isGuardedRoute,
  readSessionToken,
  SessionEndedError,
  setAuthToken,
} from "./auth-session"

const location = { reload: vi.fn(), assign: vi.fn(), replace: vi.fn() }
const authChanges = vi.fn()

function stubLocation(pathname: string) {
  vi.stubGlobal("location", {
    ...window.location,
    ...location,
    pathname,
    search: "",
    hash: "",
  })
}

/** Loads the "document" signed in as `token` (or anonymous). */
function loadPageAs(token: string | null, pathname = "/checkout/popup/main") {
  stubLocation(pathname)
  if (token !== null) localStorage.setItem("token", token)
  readSessionToken()
}

/** Another tab stores `token`; `deliver` also fires this tab's event. */
function anotherTabStores(token: string | null, { deliver = true } = {}) {
  const oldValue = localStorage.getItem("token")
  if (token === null) localStorage.removeItem("token")
  else localStorage.setItem("token", token)
  if (deliver) {
    handleStorageChange(
      new StorageEvent("storage", { key: "token", oldValue, newValue: token }),
    )
  }
}

function respondWith(status: number) {
  return vi
    .spyOn(axios, "request")
    .mockImplementation(async (config: AxiosRequestConfig) => ({
      status,
      statusText: "",
      data: {},
      headers: {},
      config,
    }))
}

function sentAuthorization(request: ReturnType<typeof respondWith>) {
  return request.mock.calls.map(
    ([config]) => (config.headers as Record<string, string>)?.Authorization,
  )
}

async function failure(promise: Promise<unknown>): Promise<unknown> {
  try {
    await promise
  } catch (error) {
    return error
  }
  throw new Error("expected the request to fail")
}

function deferred() {
  let resolve!: () => void
  const promise = new Promise<void>((r) => {
    resolve = r
  })
  return { promise, resolve }
}

/** Checkout's group join: a PATCH that only knows the cached application. */
const joinGroup = () =>
  ApplicationsService.updateMyApplication({
    popupId: "popup-1",
    salesFlowId: "flow-1",
    requestBody: { group_id: "group-1" } as never,
  })

beforeEach(() => {
  localStorage.clear()
  for (const fn of [...Object.values(location), authChanges]) fn.mockClear()
  window.addEventListener("auth-change", authChanges)
})
afterEach(() => {
  window.removeEventListener("auth-change", authChanges)
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe("API requests", () => {
  it("send this page's token", async () => {
    loadPageAs("a")
    const request = respondWith(200)

    await HumansService.getCurrentHumanInfo()

    expect(sentAuthorization(request)).toEqual(["Bearer a"])
  })

  it.each([
    ["after its storage event", true],
    ["before its storage event arrives", false],
  ])("are never sent once another tab signed someone else in (%s)", async (_, deliver) => {
    // Regression: a response for the old person resolved after the switch
    // and its follow-up PATCH went out with the new person's token.
    loadPageAs("a")
    const request = respondWith(200)
    const participation = deferred()
    const followUp = participation.promise.then(joinGroup)

    anotherTabStores("b", { deliver })
    participation.resolve()

    expect(await failure(followUp)).toBeInstanceOf(SessionEndedError)
    expect(request).not.toHaveBeenCalled()
    expect(location.reload).toHaveBeenCalledOnce()
    expect(localStorage.getItem("token")).toBe("b")
  })

  it("are never sent once another tab signed out", async () => {
    loadPageAs("a", "/portal/popup")
    const request = respondWith(200)
    const pending = deferred()
    const followUp = pending.promise.then(joinGroup)

    anotherTabStores(null)
    pending.resolve()

    expect(await failure(followUp)).toBeInstanceOf(SessionEndedError)
    expect(request).not.toHaveBeenCalled()
    expect(location.assign).toHaveBeenCalledWith(
      "/auth?redirect=%2Fportal%2Fpopup",
    )
  })

  it("adopt a first sign-in from another tab", async () => {
    loadPageAs(null)
    const request = respondWith(200)

    anotherTabStores("b")
    await HumansService.getCurrentHumanInfo()

    expect(sentAuthorization(request)).toEqual(["Bearer b"])
    expect(authChanges).toHaveBeenCalledOnce()
    expect(location.reload).not.toHaveBeenCalled()
  })
})

describe("isCurrentSessionUnauthorized", () => {
  it("is true for a 401 sent with this page's token", async () => {
    loadPageAs("a")
    respondWith(401)

    const error = await failure(HumansService.getCurrentHumanInfo())

    expect(error).toBeInstanceOf(ApiError)
    expect(isCurrentSessionUnauthorized(error)).toBe(true)
  })

  it("is false for a request sent without a token", async () => {
    loadPageAs(null)
    respondWith(401)

    const error = await failure(HumansService.getCurrentHumanInfo())

    expect(isCurrentSessionUnauthorized(error)).toBe(false)
  })

  it("is false once the page is leaving", async () => {
    loadPageAs("a")
    respondWith(401)
    const error = await failure(HumansService.getCurrentHumanInfo())

    anotherTabStores("b")

    expect(isCurrentSessionUnauthorized(error)).toBe(false)
  })

  it("is false for other errors", () => {
    expect(isCurrentSessionUnauthorized(new Error("boom"))).toBe(false)
  })
})

describe("setAuthToken", () => {
  it("signs in from anonymous in place", () => {
    loadPageAs(null)

    expect(setAuthToken("b")).toBe(false)

    expect(localStorage.getItem("token")).toBe("b")
    expect(readSessionToken()).toBe("b")
    expect(authChanges).toHaveBeenCalledOnce()
    expect(location.reload).not.toHaveBeenCalled()
  })

  it("keeps the page when the same token is stored again", () => {
    loadPageAs("b")

    expect(setAuthToken("b")).toBe(false)

    expect(location.reload).not.toHaveBeenCalled()
  })

  it("reloads when it replaces another person's token", () => {
    loadPageAs("a")

    expect(setAuthToken("b")).toBe(true)

    expect(localStorage.getItem("token")).toBe("b")
    expect(location.reload).toHaveBeenCalledOnce()
    // Re-rendering the page being left could act on the old person's data.
    expect(authChanges).not.toHaveBeenCalled()
  })

  it("writes nothing once the page is leaving", () => {
    loadPageAs("a")
    anotherTabStores("b")

    expect(setAuthToken("c")).toBe(true)

    expect(localStorage.getItem("token")).toBe("b")
    expect(location.reload).toHaveBeenCalledOnce()
  })
})

describe("clearAuthToken", () => {
  it("reloads when it ends a session", () => {
    loadPageAs("a")

    expect(clearAuthToken()).toBe(true)

    expect(localStorage.getItem("token")).toBeNull()
    expect(location.reload).toHaveBeenCalledOnce()
    expect(authChanges).not.toHaveBeenCalled()
  })

  it("only notifies when there was no session", () => {
    loadPageAs(null)

    expect(clearAuthToken()).toBe(false)

    expect(authChanges).toHaveBeenCalledOnce()
    expect(location.reload).not.toHaveBeenCalled()
  })

  it("goes where the caller says (logout)", () => {
    loadPageAs("a", "/portal/popup")

    expect(clearAuthToken({ assign: "/auth" })).toBe(true)

    expect(localStorage.getItem("token")).toBeNull()
    expect(location.assign).toHaveBeenCalledWith("/auth")
    expect(location.reload).not.toHaveBeenCalled()
  })

  it("never removes a token another tab stored since", () => {
    loadPageAs("a")
    anotherTabStores("b", { deliver: false })

    expect(clearAuthToken()).toBe(true)

    expect(localStorage.getItem("token")).toBe("b")
    expect(location.reload).toHaveBeenCalledOnce()
  })
})

const restoredFromCache = (persisted = true) =>
  handlePageShow(new PageTransitionEvent("pageshow", { persisted }))

describe("pages restored from the back/forward cache", () => {
  it("reload when they were leaving (Back after logout)", () => {
    loadPageAs("a", "/portal/popup")
    clearAuthToken({ assign: "/auth" })
    setAuthToken("b")

    restoredFromCache()

    expect(location.reload).toHaveBeenCalledOnce()
  })

  it("reload when someone else signed in meanwhile", () => {
    loadPageAs("a")
    anotherTabStores("b", { deliver: false })

    restoredFromCache()

    expect(location.reload).toHaveBeenCalledOnce()
  })

  it("stay as they are on an ordinary page load", () => {
    loadPageAs("a")
    anotherTabStores("b", { deliver: false })

    restoredFromCache(false)

    expect(location.reload).not.toHaveBeenCalled()
  })
})

describe("navigateBrowser", () => {
  it("does not override a page that is leaving", () => {
    loadPageAs("a")
    clearAuthToken()

    navigateBrowser("https://payments.example/checkout")

    expect(window.location.href).not.toBe("https://payments.example/checkout")
  })

  it("navigates otherwise", () => {
    loadPageAs("a")

    navigateBrowser("https://payments.example/checkout")

    expect(window.location.href).toBe("https://payments.example/checkout")
  })
})

describe("isGuardedRoute", () => {
  it.each([
    "/portal",
    "/portal/popup",
    "/portal/popup/passes",
  ])("treats %s as needing a session", (pathname) => {
    expect(isGuardedRoute(pathname)).toBe(true)
  })

  it.each([
    "/",
    "/thank-you",
    "/checkout/popup/main",
    "/groups/team",
    "/r/code",
    "/invite/token",
    "/u/token",
    "/popup/calendar",
    "/coming-soon",
    "/auth",
    "/portals",
  ])("treats %s as public", (pathname) => {
    expect(isGuardedRoute(pathname)).toBe(false)
  })
})

describe("token writes", () => {
  function sourceFiles(dir: string): string[] {
    return readdirSync(dir).flatMap((name) => {
      const file = path.join(dir, name)
      if (statSync(file).isDirectory()) return sourceFiles(file)
      return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [file] : []
    })
  }

  it("all go through the auth-session helpers", () => {
    const src = path.resolve(__dirname, "..")
    const direct = sourceFiles(src).filter((file) =>
      /(getItem|setItem|removeItem)\(\s*["']token["']/.test(
        readFileSync(file, "utf8"),
      ),
    )

    expect(direct.map((file) => path.relative(src, file))).toEqual([])
  })
})
