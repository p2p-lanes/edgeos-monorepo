import { act, renderHook } from "@testing-library/react"
import { toast } from "sonner"
import { describe, expect, it, vi } from "vitest"
import type { ApplicationPortalPublic, PopupPublic } from "@/client"
import { ApplicationsService } from "@/client"
import { trackGAApplicationEvent } from "@/lib/google-analytics"
import { queryKeys } from "@/lib/query-keys"
import {
  createQueryWrapper,
  createTestQueryClient,
  TestQueryProvider,
} from "@/test/query"
import type { ApplicationFormSchema } from "@/types/form-schema"
import { useSubmitApplication } from "./use-submit-application"

vi.mock("@/client", () => ({
  ApiError: class ApiError extends Error {},
  ApplicationsService: {
    updateMyApplication: vi
      .fn()
      .mockResolvedValue({ id: "app-1", status: "draft" }),
    createMyApplication: vi
      .fn()
      .mockResolvedValue({ id: "app-2", status: "draft" }),
  },
}))

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: "en" },
  }),
}))

const { mockPush, mockCreateOrResume } = vi.hoisted(() => ({
  mockPush: vi.fn(),
  mockCreateOrResume: vi.fn(),
}))

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush, replace: vi.fn() }),
}))
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock("@/lib/google-analytics", () => ({
  trackGAApplicationEvent: vi.fn(),
}))
vi.mock("@/hooks/useApplicationFee", () => ({
  useApplicationFee: () => ({
    createOrResume: mockCreateOrResume,
    isPending: false,
  }),
}))
vi.mock("@/providers/applicationProvider", () => ({
  useApplication: () => ({ updateApplication: vi.fn() }),
}))

describe("useSubmitApplication create-vs-update (rel-001 correction)", () => {
  const schema: ApplicationFormSchema = {
    base_fields: {},
    custom_fields: {},
    sections: [],
  }
  const popup = { id: "popup-1", slug: "popup-one" } as PopupPublic

  beforeEach(() => vi.clearAllMocks())

  it("updates an unambiguous application using its sales flow", async () => {
    const existing = {
      id: "app-1",
      sales_flow_id: "flow-a",
    } as ApplicationPortalPublic
    const { result } = renderHook(
      () =>
        useSubmitApplication({
          popup,
          schema,
          values: {},
          application: existing,
          validate: () => ({ isValid: true, errors: {} }),
        }),
      { wrapper: TestQueryProvider },
    )

    await act(async () => result.current.handleDraft())

    expect(ApplicationsService.updateMyApplication).toHaveBeenCalledWith(
      expect.objectContaining({ salesFlowId: "flow-a" }),
    )
    expect(ApplicationsService.createMyApplication).not.toHaveBeenCalled()
    expect(trackGAApplicationEvent).not.toHaveBeenCalled()
  })

  it("creates when this door has no application yet", async () => {
    /* The caller resolves `application` for the door being submitted for
       (sdd/sales-flows-rediseno), so null means this door genuinely has
       none — not that another door's is in hand.

       This used to create whenever the gathering had more than one flow,
       even with a draft open, because `application` was popup-scoped and
       could not be proven to belong here. That trade would now break
       editing: the backend's per-human-per-flow guard refuses the second
       application. */
    const { result } = renderHook(
      () =>
        useSubmitApplication({
          popup,
          schema,
          values: {},
          application: null,
          validate: () => ({ isValid: true, errors: {} }),
          salesFlowId: "flow-b",
        }),
      { wrapper: TestQueryProvider },
    )

    await act(async () => result.current.handleDraft())

    expect(ApplicationsService.createMyApplication).toHaveBeenCalled()
    expect(ApplicationsService.updateMyApplication).not.toHaveBeenCalled()
    expect(trackGAApplicationEvent).toHaveBeenCalledWith({
      eventName: "application_draft_saved",
      popup,
      applicationId: "app-2",
      salesFlowId: "flow-b",
    })
  })

  it("edits this door's own draft instead of opening a second one", async () => {
    const applications = [
      { id: "app-1", sales_flow_id: "flow-a" },
      { id: "app-2", sales_flow_id: "flow-b" },
    ] as ApplicationPortalPublic[]
    const existing = applications[1]
    const { result } = renderHook(
      () =>
        useSubmitApplication({
          popup,
          schema,
          values: {},
          application: existing,
          validate: () => ({ isValid: true, errors: {} }),
          salesFlowId: "flow-b",
        }),
      { wrapper: TestQueryProvider },
    )

    await act(async () => result.current.handleDraft())

    expect(ApplicationsService.updateMyApplication).toHaveBeenCalledWith(
      expect.objectContaining({ salesFlowId: "flow-b" }),
    )
    expect(ApplicationsService.createMyApplication).not.toHaveBeenCalled()
    expect(trackGAApplicationEvent).not.toHaveBeenCalled()
  })

  it("tracks a successful submission, including one awaiting its fee", async () => {
    vi.mocked(ApplicationsService.createMyApplication).mockResolvedValueOnce({
      id: "app-2",
      status: "pending_fee",
      sales_flow_id: "flow-b",
    } as ApplicationPortalPublic)
    const { result } = renderHook(
      () =>
        useSubmitApplication({
          popup,
          schema,
          values: {},
          application: null,
          validate: () => ({ isValid: true, errors: {} }),
          salesFlowId: "flow-b",
        }),
      { wrapper: TestQueryProvider },
    )

    await act(async () =>
      result.current.handleSubmit({ preventDefault: vi.fn() } as never),
    )

    expect(trackGAApplicationEvent).toHaveBeenCalledWith({
      eventName: "application_submitted",
      popup,
      applicationId: "app-2",
      salesFlowId: "flow-b",
    })
  })

  it("tracks submission of an existing draft", async () => {
    const { result } = renderHook(
      () =>
        useSubmitApplication({
          popup,
          schema,
          values: {},
          application: {
            id: "app-1",
            status: "draft",
            sales_flow_id: "flow-a",
          } as ApplicationPortalPublic,
          validate: () => ({ isValid: true, errors: {} }),
        }),
      { wrapper: TestQueryProvider },
    )

    await act(async () =>
      result.current.handleSubmit({ preventDefault: vi.fn() } as never),
    )

    expect(trackGAApplicationEvent).toHaveBeenCalledWith({
      eventName: "application_submitted",
      popup,
      applicationId: "app-1",
      salesFlowId: "flow-a",
    })
  })

  it("does not track failed saves or invalid submissions", async () => {
    vi.mocked(ApplicationsService.createMyApplication).mockRejectedValueOnce(
      new Error("save failed"),
    )
    const { result } = renderHook(
      () =>
        useSubmitApplication({
          popup,
          schema,
          values: {},
          application: null,
          validate: () => ({ isValid: false, errors: { email: "required" } }),
        }),
      { wrapper: TestQueryProvider },
    )

    await act(async () => result.current.handleDraft())
    await act(async () =>
      result.current.handleSubmit({ preventDefault: vi.fn() } as never),
    )

    expect(trackGAApplicationEvent).not.toHaveBeenCalled()
  })

  it("does not count edits to an already submitted application as new submissions", async () => {
    const { result } = renderHook(
      () =>
        useSubmitApplication({
          popup,
          schema,
          values: {},
          application: {
            id: "app-1",
            status: "in review",
            sales_flow_id: "flow-a",
          } as ApplicationPortalPublic,
          validate: () => ({ isValid: true, errors: {} }),
        }),
      { wrapper: TestQueryProvider },
    )

    await act(async () =>
      result.current.handleSubmit({ preventDefault: vi.fn() } as never),
    )

    expect(trackGAApplicationEvent).not.toHaveBeenCalled()
  })

  describe("fee payment outcome", () => {
    const originalLocation = window.location

    beforeEach(() => {
      vi.mocked(ApplicationsService.createMyApplication).mockResolvedValueOnce({
        id: "app-2",
        status: "pending_fee",
        sales_flow_id: "flow-b",
      } as ApplicationPortalPublic)
      Object.defineProperty(window, "location", {
        configurable: true,
        value: { href: "http://demo.localhost/portal/popup-one/application" },
      })
    })

    afterEach(() => {
      Object.defineProperty(window, "location", {
        configurable: true,
        value: originalLocation,
      })
    })

    async function submit() {
      const { result } = renderHook(
        () =>
          useSubmitApplication({
            popup,
            schema,
            values: {},
            application: null,
            validate: () => ({ isValid: true, errors: {} }),
            salesFlowId: "flow-b",
          }),
        { wrapper: TestQueryProvider },
      )
      await act(async () =>
        result.current.handleSubmit({ preventDefault: vi.fn() } as never),
      )
    }

    it("treats an already-paid fee as a submitted application", async () => {
      mockCreateOrResume.mockResolvedValueOnce({
        outcome: "already_paid",
        checkoutUrl: "",
      })

      await submit()

      expect(mockCreateOrResume).toHaveBeenCalledWith("app-2")
      expect(toast.success).toHaveBeenCalledWith(
        "application.submitted_title",
        { description: "application.submitted_description" },
      )
      expect(toast.error).not.toHaveBeenCalled()
      expect(mockPush).toHaveBeenCalledWith("/portal/popup-one")
    })

    it("resumes an already-pending checkout", async () => {
      mockCreateOrResume.mockResolvedValueOnce({
        outcome: "already_pending",
        checkoutUrl: "https://checkout.example/pay/1",
      })

      await submit()

      expect(window.location.href).toContain("https://checkout.example/pay/1")
      expect(toast.error).not.toHaveBeenCalled()
      expect(mockPush).not.toHaveBeenCalled()
    })

    it("shows the submit error when a checkout has no URL", async () => {
      mockCreateOrResume.mockResolvedValueOnce({
        outcome: "already_pending",
        checkoutUrl: "",
      })

      await submit()

      expect(toast.error).toHaveBeenCalledWith(
        "application.submit_error_title",
        { description: "application.submit_error_description" },
      )
      expect(mockPush).not.toHaveBeenCalled()
    })
  })

  it("refreshes the person after saving, since the application writes their profile", async () => {
    const client = createTestQueryClient()
    client.setQueryData(queryKeys.profile.current, { id: "human-1" })
    client.setQueryData(queryKeys.groups.privateEventOptions("popup-1"), [])
    const { result } = renderHook(
      () =>
        useSubmitApplication({
          popup,
          schema,
          values: {},
          application: {
            id: "app-1",
            sales_flow_id: "flow-a",
          } as ApplicationPortalPublic,
          validate: () => ({ isValid: true, errors: {} }),
        }),
      { wrapper: createQueryWrapper(client) },
    )

    await act(async () => result.current.handleDraft())

    expect(client.getQueryState(queryKeys.profile.current)?.isInvalidated).toBe(
      true,
    )
    expect(
      client.getQueryState(queryKeys.groups.privateEventOptions("popup-1"))
        ?.isInvalidated,
    ).toBe(true)
  })
})
