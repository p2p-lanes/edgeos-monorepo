import { QueryObserver } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { queryKeys } from "@/lib/query-keys"
import { createTestQueryClient } from "@/test/query"
import {
  discardSessionToken,
  endSession,
  isIdentityScopedQuery,
  resetSessionOwnerForTests,
  startSession,
  syncSessionFromStorage,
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

function seededClient(owner: string) {
  const client = createTestQueryClient()
  client.setQueryData(queryKeys.profile.current, { id: owner })
  client.setQueryData(queryKeys.applications.mine(), [{ id: `app-${owner}` }])
  client.setQueryData(queryKeys.checkout.runtime("summit", "attendee"), {
    owner,
  })
  client.setQueryData(PRIMARY_FLOW, { flow_slug: "attendee" })
  return client
}

beforeEach(() => {
  localStorage.clear()
  resetSessionOwnerForTests()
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
  it("drops the previous person's data when someone else signs in", () => {
    localStorage.setItem("token", fakeToken("human-a"))
    const client = seededClient("human-a")

    startSession(client, fakeToken("human-b"))

    expect(localStorage.getItem("token")).toBe(fakeToken("human-b"))
    expect(client.getQueryData(queryKeys.profile.current)).toBeUndefined()
    expect(client.getQueryData(queryKeys.applications.mine())).toBeUndefined()
    expect(
      client.getQueryData(queryKeys.checkout.runtime("summit", "attendee")),
    ).toBeUndefined()
    expect(client.getQueryData(PRIMARY_FLOW)).toEqual({ flow_slug: "attendee" })
  })

  it("keeps the cache when the same person signs in again", () => {
    localStorage.setItem("token", fakeToken("human-a"))
    const client = seededClient("human-a")

    startSession(client, fakeToken("human-a"))

    expect(client.getQueryData(queryKeys.profile.current)).toEqual({
      id: "human-a",
    })
  })

  it("keeps an anonymous cache when someone signs in", () => {
    const client = createTestQueryClient()
    client.setQueryData(queryKeys.checkout.runtime("summit", "attendee"), {
      anonymous: true,
    })

    startSession(client, fakeToken("human-a"))

    expect(
      client.getQueryData(queryKeys.checkout.runtime("summit", "attendee")),
    ).toEqual({ anonymous: true })
  })

  it("drops the person's data on sign-out", () => {
    localStorage.setItem("token", fakeToken("human-a"))
    const client = seededClient("human-a")

    endSession(client)

    expect(localStorage.getItem("token")).toBeNull()
    expect(client.getQueryData(queryKeys.profile.current)).toBeUndefined()
    expect(client.getQueryData(queryKeys.applications.mine())).toBeUndefined()
    expect(client.getQueryData(PRIMARY_FLOW)).toEqual({ flow_slug: "attendee" })
  })

  it("remembers whose data is cached after a rejected token is dropped", () => {
    localStorage.setItem("token", fakeToken("human-a"))
    const client = seededClient("human-a")

    discardSessionToken()
    expect(client.getQueryData(queryKeys.profile.current)).toBeDefined()
    startSession(client, fakeToken("human-b"))

    expect(client.getQueryData(queryKeys.profile.current)).toBeUndefined()
  })

  it("follows a sign-in as someone else in another tab", () => {
    localStorage.setItem("token", fakeToken("human-a"))
    const client = seededClient("human-a")
    syncSessionFromStorage(client) // owner: human-a

    localStorage.setItem("token", fakeToken("human-b"))
    syncSessionFromStorage(client)

    expect(client.getQueryData(queryKeys.profile.current)).toBeUndefined()
  })

  it("refetches what is on screen with the new person's token", async () => {
    localStorage.setItem("token", fakeToken("human-a"))
    const client = createTestQueryClient()
    const watcher = new QueryObserver(client, {
      queryKey: queryKeys.profile.current,
      queryFn: async () => localStorage.getItem("token"),
      staleTime: Number.POSITIVE_INFINITY,
    })
    const stop = watcher.subscribe(() => {})
    await vi.waitFor(() =>
      expect(client.getQueryData(queryKeys.profile.current)).toBe(
        fakeToken("human-a"),
      ),
    )

    startSession(client, fakeToken("human-b"))

    await vi.waitFor(() =>
      expect(client.getQueryData(queryKeys.profile.current)).toBe(
        fakeToken("human-b"),
      ),
    )
    stop()
  })
})
