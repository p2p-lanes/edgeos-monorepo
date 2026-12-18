import axios, { type AxiosRequestConfig } from "axios"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApiError, HumansService } from "@/client"
import "@/lib/api-client"
import { isCurrentSessionUnauthorized } from "./auth-session"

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

beforeEach(() => localStorage.clear())
afterEach(() => vi.restoreAllMocks())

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
