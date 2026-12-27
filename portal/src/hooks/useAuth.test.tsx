import { act, renderHook } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { createQueryWrapper } from "@/test/query"
import useAuth from "./useAuth"

const push = vi.fn()
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }))
vi.mock("@/client", async (original) => ({
  ...(await original<typeof import("@/client")>()),
  HumansService: { getCurrentHumanInfo: vi.fn(() => new Promise(() => {})) },
}))

afterEach(() => vi.unstubAllGlobals())

describe("useAuth logout", () => {
  it("loads the login page fresh, so nothing in flight survives", () => {
    const assign = vi.fn()
    vi.stubGlobal("location", { ...window.location, assign })
    localStorage.setItem("token", "a")
    const { result } = renderHook(() => useAuth(), {
      wrapper: createQueryWrapper(),
    })

    act(() => result.current.logout())

    expect(localStorage.getItem("token")).toBeNull()
    expect(assign).toHaveBeenCalledExactlyOnceWith("/auth")
    expect(push).not.toHaveBeenCalled()
  })
})
