import { renderHook, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import type { ApplicationPortalPublic, PaymentPortalPublic } from "@/client"
import { ApplicationsService, PaymentsService } from "@/client"
import { humanPaymentsQueryOptions } from "@/hooks/useHumanPaymentsQuery"
import { trackGAApplicationFeePurchase } from "@/lib/google-analytics"
import { queryKeys } from "@/lib/query-keys"
import {
  createQueryWrapper,
  createTestQueryClient,
  TestQueryProvider,
} from "@/test/query"
import { useFeePaymentConfirmation } from "./fee-payment-banner"

vi.mock("@/client", () => ({
  ApplicationsService: { listMyApplications: vi.fn() },
  PaymentsService: { listMyPayments: vi.fn() },
}))
vi.mock("@/lib/google-analytics", () => ({
  trackGAApplicationFeePurchase: vi.fn(),
}))
vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const application = {
  id: "app-1",
  status: "pending_fee",
} as ApplicationPortalPublic

describe("useFeePaymentConfirmation GA4", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(ApplicationsService.listMyApplications).mockResolvedValue({
      results: [{ ...application, status: "in review" }],
    } as Awaited<ReturnType<typeof ApplicationsService.listMyApplications>>)
  })

  it("tracks the approved fee for the returning application", async () => {
    const fee = {
      id: "fee-1",
      application_id: application.id,
      payment_type: "application_fee",
      status: "approved",
      popup_id: "popup-1",
      amount: "999",
    } as PaymentPortalPublic
    vi.mocked(PaymentsService.listMyPayments).mockResolvedValue({
      results: [{ ...fee, id: "other", application_id: "app-2" }, fee],
    } as Awaited<ReturnType<typeof PaymentsService.listMyPayments>>)

    const { result } = renderHook(
      () => useFeePaymentConfirmation(application, true),
      { wrapper: TestQueryProvider },
    )

    await waitFor(() => expect(result.current.paymentConfirmed).toBe(true))
    await waitFor(() =>
      expect(trackGAApplicationFeePurchase).toHaveBeenCalledWith({
        payment: fee,
      }),
    )
  })

  it("does not track a pending fee or a visit without a checkout return", async () => {
    vi.mocked(PaymentsService.listMyPayments).mockResolvedValue({
      results: [
        {
          id: "fee-1",
          application_id: application.id,
          payment_type: "application_fee",
          status: "pending",
        },
      ],
    } as Awaited<ReturnType<typeof PaymentsService.listMyPayments>>)

    const { result, unmount } = renderHook(
      () => useFeePaymentConfirmation(application, true),
      { wrapper: TestQueryProvider },
    )
    await waitFor(() => expect(result.current.paymentConfirmed).toBe(true))
    expect(trackGAApplicationFeePurchase).not.toHaveBeenCalled()
    unmount()

    renderHook(() => useFeePaymentConfirmation(application, false), {
      wrapper: TestQueryProvider,
    })
    expect(trackGAApplicationFeePurchase).not.toHaveBeenCalled()
  })

  it("refreshes every payments list once the fee is confirmed", async () => {
    const client = createTestQueryClient()
    const paymentsKey = humanPaymentsQueryOptions("popup-1").queryKey
    client.setQueryData(paymentsKey, { results: [] } as never)
    client.setQueryData(queryKeys.payments.byPopup("popup-1"), [])
    vi.mocked(PaymentsService.listMyPayments).mockResolvedValue({
      results: [],
      paging: { offset: 0, limit: 100, total: 0 },
    })

    const { result } = renderHook(
      () =>
        useFeePaymentConfirmation(
          { ...application, popup_id: "popup-1" },
          true,
        ),
      { wrapper: createQueryWrapper(client) },
    )

    await waitFor(() => expect(result.current.paymentConfirmed).toBe(true))
    await waitFor(() =>
      expect(client.getQueryState(paymentsKey)?.isInvalidated).toBe(true),
    )
    expect(
      client.getQueryState(queryKeys.payments.byPopup("popup-1"))
        ?.isInvalidated,
    ).toBe(true)
  })
})
