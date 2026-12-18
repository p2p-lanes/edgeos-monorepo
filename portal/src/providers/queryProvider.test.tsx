/**
 * The production QueryProvider gives each session owner its own cache.
 * Every scenario goes through the real provider: no ownership is set up by
 * hand, exactly as a page load does it.
 */
import {
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { act, render, screen, waitFor } from "@testing-library/react"
import { useState } from "react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"
import { ApiError, HumansService } from "@/client"
import { CancelablePromise } from "@/client/core/CancelablePromise"
import { currentHumanQueryOptions } from "@/hooks/currentHumanQuery"
import useGetProfile from "@/hooks/useGetProfile"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { queryKeys } from "@/lib/query-keys"
import { endSession, startSession } from "@/lib/session"
import QueryProvider from "./queryProvider"

function fakeToken(sub: string) {
  const payload = btoa(JSON.stringify({ sub })).replace(/=+$/, "")
  return `header.${payload}.signature`
}

function ownerOf(token: string | null) {
  if (!token) return null
  return JSON.parse(atob(token.split(".")[1])).sub as string
}

function unauthorized() {
  return new ApiError(
    { method: "GET", url: "/api/v1/applications/my" },
    {
      url: "/api/v1/applications/my",
      ok: false,
      status: 401,
      statusText: "Unauthorized",
      body: null,
    },
    "Unauthorized",
  )
}

/** The cache the tree is reading right now. */
const seen: { client: QueryClient | null } = { client: null }

function WhoAmI() {
  seen.client = useQueryClient()
  const signedIn = useIsAuthenticated()
  const me = useQuery({ ...currentHumanQueryOptions(), enabled: signedIn })
  return (
    <>
      <p data-testid="auth">{signedIn ? "signed-in" : "signed-out"}</p>
      <p data-testid="me">{me.data?.id ?? "nobody"}</p>
    </>
  )
}

function renderProvider(children = <WhoAmI />) {
  return render(<QueryProvider>{children}</QueryProvider>)
}

beforeEach(() => {
  localStorage.clear()
  seen.client = null
  // Answers as whoever the stored token belongs to, like the backend.
  vi.spyOn(HumansService, "getCurrentHumanInfo").mockImplementation(
    () =>
      Promise.resolve({
        id: ownerOf(localStorage.getItem("token")),
        first_name: ownerOf(localStorage.getItem("token")),
      }) as never,
  )
})

afterEach(() => {
  vi.restoreAllMocks()
  window.history.replaceState(null, "", "/")
})

it("discards the first person's cache on the first sign-in in another tab after load", async () => {
  localStorage.setItem("token", fakeToken("human-a"))
  renderProvider()
  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("human-a"),
  )
  const first = seen.client

  // Another tab signs in as someone else: only the storage event arrives.
  localStorage.setItem("token", fakeToken("human-b"))
  act(() => {
    window.dispatchEvent(new StorageEvent("storage", { key: "token" }))
  })

  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("human-b"),
  )
  expect(seen.client).not.toBe(first)
  expect(seen.client?.getQueryData(queryKeys.profile.current)).toEqual({
    id: "human-b",
    first_name: "human-b",
  })
})

it("discards the cache when another tab signs out", async () => {
  localStorage.setItem("token", fakeToken("human-a"))
  renderProvider()
  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("human-a"),
  )

  localStorage.removeItem("token")
  act(() => {
    window.dispatchEvent(new StorageEvent("storage", { key: "token" }))
  })

  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("nobody"),
  )
  expect(seen.client?.getQueryData(queryKeys.profile.current)).toBeUndefined()
})

it("never lets a late profile update from the previous person reach the next one", async () => {
  localStorage.setItem("token", fakeToken("human-a"))
  let answerUpdate: (value: unknown) => void = () => {}
  vi.spyOn(HumansService, "updateCurrentHuman").mockImplementation(
    () =>
      new CancelablePromise((resolve) => {
        answerUpdate = resolve
      }) as never,
  )
  const profile: { current: ReturnType<typeof useGetProfile> | null } = {
    current: null,
  }
  function EditProfile() {
    profile.current = useGetProfile()
    return null
  }
  renderProvider(
    <>
      <WhoAmI />
      <EditProfile />
    </>,
  )
  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("human-a"),
  )
  void profile.current?.updateProfile({ first_name: "Edited by A" })

  act(() => startSession(fakeToken("human-b")))
  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("human-b"),
  )
  await act(async () => {
    answerUpdate({ id: "human-a", first_name: "Edited by A" })
  })

  expect(seen.client?.getQueryData(queryKeys.profile.current)).toEqual({
    id: "human-b",
    first_name: "human-b",
  })
  expect(screen.getByTestId("me").textContent).toBe("human-b")
})

it("never lets a late mutation callback from the previous person write into the next cache", async () => {
  localStorage.setItem("token", fakeToken("human-a"))
  let answer: (value: string) => void = () => {}
  const mutate: { current: (() => void) | null } = { current: null }
  function SaveSomething() {
    const client = useQueryClient()
    const mutation = useMutation({
      mutationFn: () =>
        new Promise<string>((resolve) => {
          answer = resolve
        }),
      onSuccess: (owner) =>
        client.setQueryData(queryKeys.applications.mine(), [{ owner }]),
    })
    mutate.current = () => mutation.mutate()
    return null
  }
  renderProvider(
    <>
      <WhoAmI />
      <SaveSomething />
    </>,
  )
  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("human-a"),
  )
  act(() => mutate.current?.())

  act(() => startSession(fakeToken("human-b")))
  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("human-b"),
  )
  await act(async () => answer("human-a"))

  expect(
    seen.client?.getQueryData(queryKeys.applications.mine()),
  ).toBeUndefined()
})

it("signs out fully on a 401 during checkout, without leaving the page", async () => {
  window.history.replaceState(null, "", "/checkout/festival")
  localStorage.setItem("token", fakeToken("human-a"))
  function Applications() {
    const signedIn = useIsAuthenticated()
    useQuery({
      queryKey: queryKeys.applications.mine(),
      queryFn: () => Promise.reject(unauthorized()),
      enabled: signedIn,
      retry: false,
    })
    return null
  }
  renderProvider(
    <>
      <WhoAmI />
      <Applications />
    </>,
  )

  await waitFor(() =>
    expect(screen.getByTestId("auth").textContent).toBe("signed-out"),
  )
  expect(localStorage.getItem("token")).toBeNull()
  expect(screen.getByTestId("me").textContent).toBe("nobody")
  expect(seen.client?.getQueryData(queryKeys.profile.current)).toBeUndefined()
  expect(window.location.pathname).toBe("/checkout/festival")
})

it("ignores a late 401 answered for the previous person", async () => {
  localStorage.setItem("token", fakeToken("human-a"))
  const rejects: Array<(error: unknown) => void> = []
  function Pending() {
    useQuery({
      queryKey: ["slow-personal-list"],
      queryFn: () =>
        new Promise((_resolve, fail) => {
          rejects.push(fail)
        }),
      retry: false,
    })
    return null
  }
  renderProvider(
    <>
      <WhoAmI />
      <Pending />
    </>,
  )
  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("human-a"),
  )

  act(() => startSession(fakeToken("human-b")))
  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("human-b"),
  )
  // Person A's request (the first one) is answered only now.
  await act(async () => rejects[0]?.(unauthorized()))

  expect(ownerOf(localStorage.getItem("token"))).toBe("human-b")
  expect(screen.getByTestId("auth").textContent).toBe("signed-in")
})

it("keeps the cache and the screen when a signed-out visitor signs in", async () => {
  const typed: { set: ((value: string) => void) | null } = { set: null }
  function Draft() {
    const [value, setValue] = useState("")
    typed.set = setValue
    return <p data-testid="draft">{value}</p>
  }
  renderProvider(
    <>
      <WhoAmI />
      <Draft />
    </>,
  )
  const anonymous = seen.client
  act(() => typed.set?.("half-filled checkout"))

  act(() => startSession(fakeToken("human-a")))

  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("human-a"),
  )
  expect(seen.client).toBe(anonymous)
  expect(screen.getByTestId("draft").textContent).toBe("half-filled checkout")
})

it("starts a signed-out cache on sign-out in this tab", async () => {
  localStorage.setItem("token", fakeToken("human-a"))
  renderProvider()
  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("human-a"),
  )
  const first = seen.client

  act(() => endSession())

  await waitFor(() =>
    expect(screen.getByTestId("me").textContent).toBe("nobody"),
  )
  expect(seen.client).not.toBe(first)
  expect(seen.client?.getQueryData(queryKeys.profile.current)).toBeUndefined()
})
