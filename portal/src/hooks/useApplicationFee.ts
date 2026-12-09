"use client"

import { useMutation } from "@tanstack/react-query"
import { useState } from "react"
import { PaymentsService } from "@/client"

export type FeeOutcome = "created" | "already_pending" | "already_paid"

export interface FeeResult {
  outcome: FeeOutcome
  checkoutUrl: string
}

interface UseApplicationFeeResult {
  createOrResume: (applicationId: string) => Promise<FeeResult>
  isPending: boolean
  error: Error | null
  lastResult: FeeResult | null
}

const CHECKOUT_URL_MARKER = "Checkout URL: "

/**
 * Map an error thrown by `createMyApplicationFee` to a fee outcome, or null
 * when it is not a 409 the portal can recover from.
 *
 * The backend answers 409 in two cases:
 * - "A pending fee payment already exists. Checkout URL: {url}" → resume it.
 * - "The application fee has already been paid" → the previous payment was
 *   settled at the provider; the backend already approved it and moved the
 *   application out of pending_fee, so there is nothing left to pay.
 */
export function mapApplicationFeeConflict(err: unknown): FeeResult | null {
  const anyErr = err as Record<string, unknown> | null | undefined
  const status =
    (anyErr?.status as number | undefined) ??
    (anyErr?.statusCode as number | undefined)
  if (status !== 409) return null

  const detail =
    (anyErr?.body as Record<string, unknown> | undefined)?.detail ??
    anyErr?.message ??
    ""
  const detailStr = String(detail)

  if (/already\s+been\s+paid/i.test(detailStr)) {
    return { outcome: "already_paid", checkoutUrl: "" }
  }

  const idx = detailStr.indexOf(CHECKOUT_URL_MARKER)
  const checkoutUrl =
    idx !== -1 ? detailStr.slice(idx + CHECKOUT_URL_MARKER.length).trim() : ""
  return { outcome: "already_pending", checkoutUrl }
}

export function useApplicationFee(): UseApplicationFeeResult {
  const [lastResult, setLastResult] = useState<FeeResult | null>(null)

  const mutation = useMutation({
    mutationFn: async (applicationId: string): Promise<FeeResult> => {
      try {
        const result = await PaymentsService.createMyApplicationFee({
          requestBody: { application_id: applicationId },
        })
        const checkoutUrl = result.checkout_url ?? ""
        return { outcome: "created", checkoutUrl }
      } catch (err: unknown) {
        const conflict = mapApplicationFeeConflict(err)
        if (conflict) return conflict
        // Any other error: re-throw so React Query treats it as error
        throw err
      }
    },
    onSuccess: (data) => {
      setLastResult(data)
    },
  })

  return {
    createOrResume: mutation.mutateAsync,
    isPending: mutation.isPending,
    error: mutation.error,
    lastResult,
  }
}
