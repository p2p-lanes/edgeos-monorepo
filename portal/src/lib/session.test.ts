import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { queryKeys } from "@/lib/query-keys"
import {
  endSession,
  isIdentityScopedQuery,
  readSessionOwner,
  startSession,
  subscribeSession,
  tokenSubject,
} from "./session"

function fakeToken(sub: string) {
  const payload = btoa(JSON.stringify({ sub }))
    .replace(/=+$/, "")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
  return `header.${payload}.signature`
}

const PRIMARY_FLOW = ["portal-primary-sales-flow", "summit"]

beforeEach(() => {
  localStorage.clear()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe("tokenSubject", () => {
  it("reads the human id from a session token", () => {
    expect(tokenSubject(fakeToken("human-a"))).toBe("human-a")
  })

  it("labels an unreadable token so it matches nobody else", () => {
    expect(tokenSubject("not-a-jwt")).toBe("opaque:not-a-jwt")
    expect(tokenSubject(null)).toBeNull()
  })
})

describe("isIdentityScopedQuery", () => {
  it.each([
    [queryKeys.profile.current, true],
    [queryKeys.applications.mine(), true],
    [queryKeys.checkout.runtime("summit"), true],
    [["portal-events", "popup-1"], true],
    [PRIMARY_FLOW, false],
    [queryKeys.popups.public("en"), false],
    [queryKeys.popups.portal("en"), true],
  ])("%j → %s", (key, scoped) => {
    expect(isIdentityScopedQuery(key)).toBe(scoped)
  })
})

describe("session transitions", () => {
  it("stores or drops the token and tells subscribers and auth listeners", () => {
    const listener = vi.fn()
    const authChange = vi.fn()
    const unsubscribe = subscribeSession(listener)
    window.addEventListener("auth-change", authChange)

    startSession(fakeToken("human-a"))
    expect(readSessionOwner()).toBe("human-a")
    endSession()
    expect(readSessionOwner()).toBeNull()

    expect(listener).toHaveBeenCalledTimes(2)
    expect(authChange).toHaveBeenCalledTimes(2)
    unsubscribe()
    window.removeEventListener("auth-change", authChange)
  })
})
