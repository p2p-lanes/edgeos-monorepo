"use client"

import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useEffect, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { toast } from "sonner"
import type { ApplicationPortalPublic } from "@/client"
import { ApplicationsService, PaymentsService } from "@/client"
import { trackGAApplicationFeePurchase } from "@/lib/google-analytics"
import { invalidatePaymentData } from "@/lib/payment-invalidation"
import { queryKeys } from "@/lib/query-keys"

const MAX_POLL_ATTEMPTS = 20

interface FeePaymentBannerProps {
  application: ApplicationPortalPublic
  isReturnFromCheckout: boolean
}

export function useFeePaymentConfirmation(
  application: ApplicationPortalPublic,
  isReturnFromCheckout: boolean,
) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [isPolling, setIsPolling] = useState(isReturnFromCheckout)
  const [paymentConfirmed, setPaymentConfirmed] = useState(false)
  const pollAttemptsRef = useRef(0)

  const { data: polledApps } = useQuery({
    queryKey: [...queryKeys.applications.mine(), "fee-poll"],
    queryFn: async () => {
      const result = await ApplicationsService.listMyApplications()
      return result.results
    },
    refetchInterval: isPolling ? 3_000 : false,
    enabled: isPolling,
  })

  const { data: feePayments } = useQuery({
    queryKey: [
      ...queryKeys.payments.all,
      "application-fee-return",
      application.id,
    ],
    queryFn: async () => {
      const result = await PaymentsService.listMyPayments({
        applicationId: application.id,
      })
      return result.results
    },
    refetchInterval: isPolling ? 3_000 : false,
    enabled: isReturnFromCheckout,
  })

  // React to poll results — stop polling when fee is resolved
  useEffect(() => {
    if (!isPolling || !polledApps) return

    pollAttemptsRef.current += 1

    const updated = polledApps.find((a) => a.id === application.id)
    if (updated && updated.status !== "pending_fee") {
      setIsPolling(false)
      setPaymentConfirmed(true)
      // The fee is a payment: refresh the applications and every payments
      // list (this screen's fee lookup included), as checkout does.
      void invalidatePaymentData(queryClient, application.popup_id)
      toast.success(t("application.fee.confirmation_toast"))
      return
    }

    if (pollAttemptsRef.current >= MAX_POLL_ATTEMPTS) {
      setIsPolling(false)
      toast.error(t("application.fee.confirmation_error"))
    }
  }, [
    polledApps,
    isPolling,
    application.id,
    application.popup_id,
    queryClient,
    t,
  ])

  useEffect(() => {
    if (!isReturnFromCheckout || !feePayments) return
    const approvedFee = feePayments.find(
      (payment) =>
        payment.application_id === application.id &&
        payment.payment_type === "application_fee" &&
        payment.status === "approved",
    )
    if (approvedFee) {
      trackGAApplicationFeePurchase({ payment: approvedFee })
    }
  }, [application.id, feePayments, isReturnFromCheckout])

  return { isPolling, paymentConfirmed }
}

export function FeePaymentBanner({
  application,
  isReturnFromCheckout,
}: FeePaymentBannerProps) {
  const { t } = useTranslation()
  const { isPolling, paymentConfirmed } = useFeePaymentConfirmation(
    application,
    isReturnFromCheckout,
  )

  // Polling view — returning from checkout, waiting for confirmation
  if (isReturnFromCheckout && isPolling) {
    return (
      <div className="mx-8 md:mx-12 mb-6 rounded-lg border border-amber-200 bg-amber-50 p-4">
        <div className="flex items-start gap-3">
          <div className="flex-1">
            <h3 className="font-semibold text-amber-900">
              {t("application.fee.processing_title")}
            </h3>
            <p className="mt-1 text-sm text-amber-700">
              {t("application.fee.processing_description")}
            </p>
          </div>
          <div className="h-5 w-5 animate-spin rounded-full border-2 border-amber-400 border-t-transparent" />
        </div>
      </div>
    )
  }

  // Confirmed view — payment resolved after polling
  if (isReturnFromCheckout && paymentConfirmed) {
    return (
      <div className="mx-8 md:mx-12 mb-6 rounded-lg border border-green-200 bg-green-50 p-4">
        <div className="flex items-start gap-3">
          <div className="flex-1">
            <h3 className="font-semibold text-green-900">
              {t("application.fee.confirmed_title")}
            </h3>
            <p className="mt-1 text-sm text-green-700">
              {t("application.fee.confirmed_description")}
            </p>
          </div>
        </div>
      </div>
    )
  }

  return null
}
