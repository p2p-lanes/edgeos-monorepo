/**
 * The checkout's mount-time actions (joining a group, releasing a pending
 * payment) must not run again when the cache is reset because the signed-in
 * person changed. Real QueryProvider and cache; the providers that would hit
 * the network are replaced by stand-ins that read the same queries.
 */
import { useQuery } from "@tanstack/react-query"
import { act, cleanup, render, screen, waitFor } from "@testing-library/react"
import { type ReactNode, useEffect, useRef } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ApplicationsService } from "@/client"
import {
  dispatchAuthChange,
  useIsAuthenticated,
} from "@/hooks/useIsAuthenticated"
import { readAuthToken } from "@/lib/auth-session"
import QueryProvider from "@/providers/queryProvider"
import { PopupCheckoutContent } from "./PopupCheckoutContent"

const mocks = vi.hoisted(() => ({
  checkoutState: "form",
  joinGroupAsApplicant: vi.fn(),
  releasePendingPayment: vi.fn(),
  checkoutMounts: vi.fn(),
  setCityPreselected: vi.fn(),
}))

/** Lets a response arrive after React Query has notified its readers. */
const network = () => new Promise((resolve) => setTimeout(resolve, 20))

/** Answers for whoever the stored token belongs to. */
async function fetchMyApplications() {
  const person = readAuthToken()
  await network()
  return [
    {
      id: `application-${person}`,
      sales_flow_id: "flow-main",
      status: "accepted",
      group_id: null,
    },
  ]
}

vi.mock("@/providers/applicationProvider", async () => {
  const { useQuery } = await import("@tanstack/react-query")
  const { useIsAuthenticated } = await import("@/hooks/useIsAuthenticated")
  return {
    useApplication: () => {
      const { data } = useQuery({
        queryKey: ["applications", "mine"],
        queryFn: fetchMyApplications,
        enabled: useIsAuthenticated(),
      })
      return { getRelevantApplication: () => data?.[0] ?? null }
    },
  }
})

// Stand-in with the real provider's guard: release once per mount.
vi.mock("@/providers/checkoutProvider", async () => {
  const { useApplication } = await import("@/providers/applicationProvider")
  return {
    CheckoutProvider: ({ children }: { children: ReactNode }) => {
      const application = useApplication().getRelevantApplication()
      const hasFiredReleaseRef = useRef(false)
      useEffect(() => {
        mocks.checkoutMounts()
      }, [])
      useEffect(() => {
        if (!application || hasFiredReleaseRef.current) return
        hasFiredReleaseRef.current = true
        mocks.releasePendingPayment(application.id)
      }, [application])
      return <div>passes-flow {children}</div>
    },
  }
})

vi.mock("../hooks/useCheckoutState", () => ({
  default: () => ({
    checkoutState: mocks.checkoutState,
    isSubmitting: false,
    errorMessage: null,
    handleSubmit: vi.fn(),
    setCheckoutState: vi.fn(),
    joinGroupAsApplicant: mocks.joinGroupAsApplicant,
  }),
}))

vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({
    getCity: () => ({ slug: "popup-slug" }),
    setCityPreselected: mocks.setCityPreselected,
  }),
}))
vi.mock("@/hooks/useApplicationSchema", () => ({
  useApplicationSchema: () => ({ data: undefined, isLoading: false }),
}))
vi.mock("@/hooks/useAuth", () => ({ default: () => ({ user: null }) }))
vi.mock("@/hooks/useResolvedAttendees", () => ({ default: () => [] }))
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}))
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))
vi.mock("framer-motion", () => ({
  AnimatePresence: ({ children }: { children: ReactNode }) => children,
  motion: { div: ({ children }: { children: ReactNode }) => children },
}))
vi.mock("@/components/checkout-flow/ScrollyCheckoutFlow", () => ({
  default: () => null,
}))
vi.mock("@/components/Sidebar/SidebarComponents", () => ({
  SidebarProvider: ({ children }: { children: ReactNode }) => children,
}))
vi.mock("@/providers/passesProvider", () => ({
  default: ({ children }: { children: ReactNode }) => children,
}))
vi.mock("./UserInfoForm", () => ({ default: () => <div>form</div> }))
vi.mock("./CheckoutLoginGate", () => ({ default: () => <div>login</div> }))
vi.mock("./TransitionScreen", () => ({ default: () => null }))

const popup = {
  id: "popup-1",
  slug: "popup-slug",
  name: "Popup",
  sale_type: "application",
  checkout_mode: "pass_system",
} as const

/** Like the group page: a loader until the public gathering list loads. */
function GroupPage() {
  useIsAuthenticated()
  const { isFetched } = useQuery({
    queryKey: ["popups", "portal", "public"],
    queryFn: async () => {
      await network()
      return [popup]
    },
  })
  if (!isFetched) return <p>loading</p>
  return (
    <PopupCheckoutContent
      popup={popup as never}
      background={{ className: "" }}
      groupId="group-1"
      salesFlowId="flow-main"
    />
  )
}

const signInHere = (token: string) => {
  localStorage.setItem("token", token)
  dispatchAuthChange()
}

const signInInAnotherTab = (token: string) => {
  const oldValue = readAuthToken()
  localStorage.setItem("token", token)
  window.dispatchEvent(
    new StorageEvent("storage", { key: "token", oldValue, newValue: token }),
  )
}

beforeEach(() => {
  localStorage.clear()
  localStorage.setItem("token", "a")
  mocks.checkoutState = "form"
  for (const fn of [
    mocks.joinGroupAsApplicant,
    mocks.releasePendingPayment,
    mocks.checkoutMounts,
    mocks.setCityPreselected,
  ]) {
    fn.mockClear()
  }
  vi.spyOn(ApplicationsService, "getMyParticipation").mockResolvedValue({
    type: "applicant",
  } as never)
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe.each([
  ["in this tab", signInHere],
  ["in another tab", signInInAnotherTab],
])("PopupCheckoutContent when someone else signs in %s", (_, signIn) => {
  it("does not join the group again", async () => {
    render(
      <QueryProvider>
        <GroupPage />
      </QueryProvider>,
    )
    await waitFor(() =>
      expect(mocks.joinGroupAsApplicant).toHaveBeenCalledOnce(),
    )

    const participationFetches = vi.mocked(
      ApplicationsService.getMyParticipation,
    ).mock.calls.length
    act(() => signIn("b"))

    // The reset refetched the person's data for the new token...
    await waitFor(() =>
      expect(
        vi.mocked(ApplicationsService.getMyParticipation).mock.calls.length,
      ).toBeGreaterThan(participationFetches),
    )
    // ...without remounting the checkout or re-running its auto-join.
    expect(screen.queryByText("loading")).toBeNull()
    expect(mocks.setCityPreselected).toHaveBeenCalledOnce()
    expect(mocks.joinGroupAsApplicant).toHaveBeenCalledOnce()
  })

  it("does not release a pending payment again", async () => {
    mocks.checkoutState = "passes"
    render(
      <QueryProvider>
        <GroupPage />
      </QueryProvider>,
    )
    await waitFor(() =>
      expect(mocks.releasePendingPayment).toHaveBeenCalledOnce(),
    )

    act(() => signIn("b"))

    await waitFor(() =>
      expect(
        vi.mocked(ApplicationsService.getMyParticipation),
      ).toHaveBeenCalledTimes(2),
    )
    expect(screen.getByText(/passes-flow/)).toBeTruthy()
    expect(mocks.checkoutMounts).toHaveBeenCalledOnce()
    expect(mocks.releasePendingPayment.mock.calls).toEqual([["application-a"]])
  })
})
