import { readdirSync, readFileSync, statSync } from "node:fs"
import path from "node:path"
import axios, { type AxiosRequestConfig } from "axios"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError, HumansService } from "@/client"
import "@/lib/api-client"
import {
  clearAuthToken,
  isCurrentSessionUnauthorized,
  setAuthToken,
} from "./auth-session"

/** Answers 401 once the token changed to `nextToken` mid-request. */
function respondUnauthorizedAfterSwitchTo(nextToken: string | null) {
  vi.spyOn(axios, "request").mockImplementation(
    async (config: AxiosRequestConfig) => {
      if (nextToken === null) localStorage.removeItem("token")
      else localStorage.setItem("token", nextToken)
      return {
        status: 401,
        statusText: "Unauthorized",
        data: { detail: "Not authenticated" },
        headers: {},
        config,
      }
    },
  )
}

async function failingRequest(): Promise<unknown> {
  try {
    await HumansService.getCurrentHumanInfo()
  } catch (error) {
    return error
  }
  throw new Error("expected the request to fail")
}

const reload = vi.fn()
const authChanges = vi.fn()

beforeEach(() => {
  localStorage.clear()
  reload.mockClear()
  authChanges.mockClear()
  vi.stubGlobal("location", { ...window.location, reload })
  window.addEventListener("auth-change", authChanges)
})
afterEach(() => {
  window.removeEventListener("auth-change", authChanges)
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe("isCurrentSessionUnauthorized", () => {
  it("is true for a 401 sent with the token stored now", async () => {
    localStorage.setItem("token", "a")
    respondUnauthorizedAfterSwitchTo("a")

    const error = await failingRequest()

    expect(error).toBeInstanceOf(ApiError)
    expect(isCurrentSessionUnauthorized(error)).toBe(true)
  })

  it("is false once another person signed in while the request was in flight", async () => {
    localStorage.setItem("token", "a")
    respondUnauthorizedAfterSwitchTo("b")

    expect(isCurrentSessionUnauthorized(await failingRequest())).toBe(false)
  })

  it("is false for a request sent without a token", async () => {
    respondUnauthorizedAfterSwitchTo("b")

    expect(isCurrentSessionUnauthorized(await failingRequest())).toBe(false)
  })

  it("is false when the token was removed in the meantime", async () => {
    localStorage.setItem("token", "a")
    respondUnauthorizedAfterSwitchTo(null)

    expect(isCurrentSessionUnauthorized(await failingRequest())).toBe(false)
  })

  it("is false for other errors", () => {
    expect(isCurrentSessionUnauthorized(new Error("boom"))).toBe(false)
  })
})

describe("setAuthToken", () => {
  it("signs in from anonymous in place", () => {
    expect(setAuthToken("b")).toBe(false)

    expect(localStorage.getItem("token")).toBe("b")
    expect(authChanges).toHaveBeenCalledOnce()
    expect(reload).not.toHaveBeenCalled()
  })

  it("keeps the page when the same token is stored again", () => {
    localStorage.setItem("token", "b")

    expect(setAuthToken("b")).toBe(false)

    expect(authChanges).toHaveBeenCalledOnce()
    expect(reload).not.toHaveBeenCalled()
  })

  it("reloads when it replaces another person's token", () => {
    localStorage.setItem("token", "a")

    expect(setAuthToken("b")).toBe(true)

    expect(localStorage.getItem("token")).toBe("b")
    expect(reload).toHaveBeenCalledOnce()
    // Re-rendering the page being left could act on the old person's data.
    expect(authChanges).not.toHaveBeenCalled()
  })
})

describe("clearAuthToken", () => {
  it("reloads when it ends a session", () => {
    localStorage.setItem("token", "a")

    expect(clearAuthToken()).toBe(true)

    expect(localStorage.getItem("token")).toBeNull()
    expect(reload).toHaveBeenCalledOnce()
    expect(authChanges).not.toHaveBeenCalled()
  })

  it("only notifies when there was no session", () => {
    expect(clearAuthToken()).toBe(false)

    expect(authChanges).toHaveBeenCalledOnce()
    expect(reload).not.toHaveBeenCalled()
  })

  it("notifies without reloading when the caller navigates in the app", () => {
    localStorage.setItem("token", "a")

    expect(clearAuthToken("notify")).toBe(false)

    expect(localStorage.getItem("token")).toBeNull()
    expect(authChanges).toHaveBeenCalledOnce()
    expect(reload).not.toHaveBeenCalled()
  })

  it("stays silent when the caller loads another page", () => {
    localStorage.setItem("token", "a")

    expect(clearAuthToken("none")).toBe(false)

    expect(localStorage.getItem("token")).toBeNull()
    expect(authChanges).not.toHaveBeenCalled()
    expect(reload).not.toHaveBeenCalled()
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
      /(setItem|removeItem)\(\s*["']token["']/.test(readFileSync(file, "utf8")),
    )

    expect(direct.map((file) => path.relative(src, file))).toEqual([])
  })
})
