"use client"

import { useQueryClient } from "@tanstack/react-query"
import { useRouter } from "next/navigation"
import {
  type MutableRefObject,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react"
import { useTranslation } from "react-i18next"
import { toast } from "sonner"
import type { CheckoutMode } from "@/checkout/popupCheckoutPolicy"
import {
  ApiError,
  CheckoutService,
  type PaymentProductRequest_Input as PaymentProductRequest,
  PaymentsService,
  type ProductLine,
} from "@/client"
import { withCheckoutLocale } from "@/helpers/checkout"
import { getAttribution } from "@/lib/attribution"
import { navigateBrowser } from "@/lib/browser-navigation"
import type { BuyerIdentity } from "@/lib/buyerIdentity"
import {
  getGABrowserIds,
  trackGABeginCheckout,
  trackGAPurchase,
} from "@/lib/google-analytics"
import { getMetaAttribution, trackMetaPurchase } from "@/lib/meta-pixel"
import { trackPortalTelemetry } from "@/lib/portal-telemetry"
import { queryKeys } from "@/lib/query-keys"
import { useTenant } from "@/providers/tenantProvider"
import type { AttendeePassState } from "@/types/Attendee"
import type {
  CheckoutStep,
  SelectedAccommodationItem,
  SelectedDynamicItem,
  SelectedHousingItem,
  SelectedMealPlanItem,
  SelectedMerchItem,
  SelectedPassItem,
  SelectedPatronItem,
} from "@/types/checkout"
import type { ProductsPass } from "@/types/Products"
import { buildPaymentProducts } from "./buildPaymentProducts"
import {
  dispatchPaymentError,
  extractCartMeta,
  POPUP_ENDED_READ_ONLY_DETAIL,
} from "./errorDispatch"

interface UsePaymentSubmitParams {
  applicationId: string | undefined
  popupId: string | null
  popupSlug: string | null
  salesFlowSlug?: string | null
  appCredit: string | number | null | undefined
  checkoutMode: CheckoutMode
  attendeePasses: AttendeePassState[]
  selectedPasses: SelectedPassItem[]
  housing: SelectedHousingItem | null
  accommodations: SelectedAccommodationItem[]
  /** What the checkout knows about the buyer. Folded into each booking's
   *  answers on the way out, so a contact the step stopped asking for still
   *  reaches the property. */
  buyerIdentity: BuyerIdentity
  merch: SelectedMerchItem[]
  patron: SelectedPatronItem | null
  selectedMealPlans: SelectedMealPlanItem[]
  dynamicItems: Record<string, SelectedDynamicItem[]>
  promoCode: string
  promoCodeValid: boolean
  insurance: boolean
  isEditing: boolean
  toggleEditing: (editing?: boolean) => void
  clearCart: () => void
  setCurrentStep: (step: CheckoutStep) => void
  setPromoError: (error: string | null) => void
  clearPromoCode: () => void
  paymentCompleteRef: React.MutableRefObject<boolean>
  submitMode: "application" | "open-ticketing"
  returnContext?: "direct" | "portal"
  buyerData: {
    email: string
    firstName: string
    lastName: string
    formData: Record<string, unknown>
  } | null
  editPassesEnabled: boolean
  popupName?: string | null
  popupCurrency?: string | null
  catalogProducts?: ProductsPass[]
  /** Ref from useOpenCartPersistence exposing cartId and restoreToken for the
   *  continuity-proof gate. Must be provided for open-ticketing flows; ignored
   *  in application mode. */
  openCartMetaRef?: MutableRefObject<{
    cartId: string | null
    restoreToken: string | null
  }> | null
  /** Flush function from useOpenCartPersistence — called at the START of
   *  submitPayment in open-ticketing mode to ensure cartMetaRef has fresh
   *  cid/restore_token before the purchase body is built (ADR-R8). */
  flushOpenCartSave?: (() => Promise<void>) | null
  /** Backoffice live preview: the flow is rendered for an operator, not a
   *  buyer, so checking out must never reach the payment provider. */
  previewMode?: boolean
}

interface PaymentSubmitResult {
  success: boolean
  error?: string
}

export function buildOpenTicketingProductLines(
  products: PaymentProductRequest[],
): ProductLine[] {
  const lines: ProductLine[] = []
  const mergeableLineIndexes = new Map<string, number>()

  for (const product of products) {
    const identity = product.recipient_key
      ? { recipient_key: product.recipient_key }
      : product.attendee_id
        ? { attendee_id: product.attendee_id }
        : {}
    const identityKey = product.recipient_key
      ? ["recipient", product.recipient_key]
      : product.attendee_id
        ? ["attendee", product.attendee_id]
        : ["ownerless"]
    const key = JSON.stringify([product.product_id, ...identityKey])
    const quantity = product.quantity ?? 1
    const purchaseMetadata = product.purchase_metadata ?? undefined
    const existingIndex = mergeableLineIndexes.get(key)

    // Metadata describes one concrete purchase unit. Even byte-identical
    // accommodation blobs stay separate because every room line gets its own
    // unit; different dates must never collapse behind the same product id.
    if (purchaseMetadata !== undefined) {
      lines.push({
        product_id: product.product_id,
        ...identity,
        quantity,
        purchase_metadata: purchaseMetadata,
      })
    } else if (existingIndex !== undefined) {
      const existing = lines[existingIndex]
      existing.quantity = (existing.quantity ?? 1) + quantity
    } else {
      mergeableLineIndexes.set(key, lines.length)
      lines.push({
        product_id: product.product_id,
        ...identity,
        quantity,
      })
    }
  }

  return lines
}

export function usePaymentSubmit({
  applicationId,
  popupId,
  popupSlug,
  salesFlowSlug = null,
  appCredit,
  checkoutMode,
  attendeePasses,
  selectedPasses,
  housing,
  accommodations,
  buyerIdentity,
  merch,
  patron,
  selectedMealPlans,
  dynamicItems,
  promoCode,
  promoCodeValid,
  insurance,
  isEditing,
  toggleEditing,
  clearCart,
  setCurrentStep,
  setPromoError,
  clearPromoCode,
  paymentCompleteRef,
  submitMode,
  returnContext = "direct",
  buyerData,
  editPassesEnabled,
  popupName,
  popupCurrency = null,
  catalogProducts = [],
  openCartMetaRef = null,
  flushOpenCartSave = null,
  previewMode = false,
}: UsePaymentSubmitParams) {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const { tenant } = useTenant()
  const router = useRouter()
  const [isSubmitting, setIsSubmitting] = useState(false)
  const trackedCheckoutRef = useRef<string | null>(null)

  // Reset isSubmitting when page is restored from bfcache
  useEffect(() => {
    const handlePageShow = (event: PageTransitionEvent) => {
      if (event.persisted) {
        setIsSubmitting(false)
      }
    }

    window.addEventListener("pageshow", handlePageShow)
    return () => window.removeEventListener("pageshow", handlePageShow)
  }, [])

  const submitPayment = useCallback(async (): Promise<PaymentSubmitResult> => {
    // The preview renders the real flow, pay button included. Stop here rather
    // than at the button, so no path through the UI can create a payment for
    // an event someone is still configuring.
    if (previewMode) {
      return { success: false, error: "preview" }
    }

    // Guard against double-submits that bypass the disabled-button state:
    // bfcache restore resets isSubmitting to false, and the post-success
    // reset can race the redirect. Without this, the same checkout can be
    // re-posted from the same browser session.
    if (isSubmitting || paymentCompleteRef.current) {
      return { success: false, error: "Payment already submitted" }
    }

    if (submitMode === "application" && !applicationId) {
      return { success: false, error: "Application not available" }
    }

    if (submitMode === "open-ticketing" && (!popupSlug || !buyerData)) {
      return { success: false, error: "Buyer information not available" }
    }

    if (
      submitMode === "open-ticketing" &&
      Object.values(dynamicItems).some((items) =>
        items.some(
          (item) =>
            item.quantity > 0 &&
            item.product.category?.toLowerCase() === "ticket" &&
            !selectedPasses.some((pass) => pass.productId === item.productId),
        ),
      ) &&
      (!buyerData?.email.trim() ||
        ![buyerData.firstName, buyerData.lastName].join(" ").trim())
    ) {
      const message = t("checkout.toast_buyer_incomplete_pay")
      setCurrentStep("buyer")
      toast.error(message)
      return { success: false, error: message }
    }

    // Mirror CartFooter.canContinue: any cart selection counts as "has something
    // to buy", not just selectedPasses. Tickets selected via DynamicProductStep
    // land in dynamicItems (not selectedPasses), so a passes-only guard would
    // block dynamic-tickets flows entirely.
    const hasDynamicItems = Object.values(dynamicItems).some((items) =>
      items.some((i) => i.quantity > 0),
    )
    const hasAnyCartSelection =
      selectedPasses.length > 0 ||
      !!housing ||
      accommodations.length > 0 ||
      merch.length > 0 ||
      !!patron ||
      selectedMealPlans.length > 0 ||
      hasDynamicItems

    if (!hasAnyCartSelection) {
      return {
        success: false,
        error: isEditing
          ? "Please select a new pass"
          : "Please select at least one pass",
      }
    }

    setIsSubmitting(true)
    setPromoError(null)

    const openFlowSlug = salesFlowSlug
    if (submitMode === "open-ticketing" && !openFlowSlug) {
      setIsSubmitting(false)
      return { success: false, error: "Checkout flow is unavailable" }
    }

    // Flush any pending debounced save BEFORE building the purchase body so
    // cartMetaRef has fresh cid/restore_token (ADR-R8).
    if (submitMode === "open-ticketing" && flushOpenCartSave) {
      await flushOpenCartSave()
    }

    try {
      const {
        products: productsToSend,
        recipients: recipientsToSend,
        isMonthUpgrade,
      } = buildPaymentProducts({
        attendeePasses,
        selectedPasses,
        housing,
        accommodations,
        buyerIdentity,
        merch,
        patron,
        selectedMealPlans,
        dynamicItems,
        isEditing,
        appCredit,
        checkoutMode,
        editPassesEnabled,
        submitMode,
      })

      if (popupId && popupSlug && productsToSend.length) {
        const checkout = {
          popup: {
            id: popupId,
            slug: popupSlug,
            name: popupName,
            currency: popupCurrency,
          },
          items: productsToSend,
          products: [
            ...catalogProducts,
            ...selectedPasses.map((pass) => ({
              ...pass.product,
              price: pass.price / pass.quantity,
            })),
            ...Object.values(dynamicItems)
              .flat()
              .map((item) => ({
                ...item.product,
                price: item.price / item.quantity,
              })),
          ],
          coupon: promoCodeValid ? promoCode : undefined,
        }
        const prices = new Map(
          checkout.products.map((product) => [product.id, product.price]),
        )
        const key = JSON.stringify([
          popupId,
          salesFlowSlug,
          popupCurrency,
          checkout.items
            .map((line) => ({
              id: line.product_id,
              quantity: line.quantity ?? 1,
              price: prices.get(line.product_id),
            }))
            .sort(
              (a, b) => a.id.localeCompare(b.id) || a.quantity - b.quantity,
            ),
          checkout.coupon,
        ])
        if (
          trackedCheckoutRef.current !== key &&
          trackGABeginCheckout(checkout)
        ) {
          trackedCheckoutRef.current = key
        }
      }

      const gaBrowserIds = await getGABrowserIds(
        tenant?.ga_tracking_enabled ? tenant.ga_measurement_id : null,
      )

      const attribution = getAttribution()
      const { utm_source, utm_medium, utm_campaign, utm_content } = attribution
      const result =
        submitMode === "open-ticketing"
          ? await CheckoutService.purchaseOpenTicketing({
              slug: popupSlug!,
              flowSlug: openFlowSlug!,
              requestBody: {
                ...getMetaAttribution(),
                ...gaBrowserIds,
                locale: i18n.language,
                return_context: returnContext,
                ...(Object.keys(attribution).length ? { attribution } : {}),
                products: buildOpenTicketingProductLines(productsToSend),
                recipients: recipientsToSend,
                buyer: {
                  email: buyerData!.email,
                  first_name: buyerData!.firstName,
                  last_name: buyerData!.lastName,
                  // form_data carries only custom field values; strip the form's "custom_" prefix to send raw field names.
                  form_data: Object.fromEntries(
                    Object.entries(buyerData!.formData).flatMap(
                      ([key, value]) =>
                        key.startsWith("custom_")
                          ? [[key.slice("custom_".length), value]]
                          : [],
                    ),
                  ),
                },
                coupon_code: promoCodeValid ? promoCode : undefined,
                insurance: insurance || undefined,
                // Cart continuity proof: allows the backend to supersede an
                // existing PENDING payment for the same email+popup pair.
                // The backend ignores these fields when no PENDING payment exists.
                ...extractCartMeta(openCartMetaRef),
              },
            })
          : await PaymentsService.createMyPayment({
              requestBody: {
                application_id: applicationId,
                attribution:
                  utm_source || utm_medium || utm_campaign || utm_content
                    ? { utm_source, utm_medium, utm_campaign, utm_content }
                    : undefined,
                ...gaBrowserIds,
                locale: i18n.language,
                return_context: returnContext,
                products: productsToSend,
                recipients: recipientsToSend,
                coupon_code: promoCodeValid ? promoCode : undefined,
                edit_passes: isEditing || isMonthUpgrade ? true : undefined,
                insurance: insurance || undefined,
              },
            })

      const data = result as {
        id?: string
        payment_id?: string
        status?: string
        checkout_url?: string | null
        redirect_url?: string | null
        amount?: string
        currency?: string
      }

      if (data.status === "pending" && data.checkout_url) {
        navigateBrowser(withCheckoutLocale(data.checkout_url, i18n.language))
        return { success: true }
      }

      if (data.status === "approved") {
        const paymentId = data.id ?? data.payment_id
        if (
          submitMode === "open-ticketing" &&
          popupId &&
          popupSlug &&
          paymentId
        ) {
          const purchasePayload = {
            paymentId,
            popup: {
              id: popupId,
              slug: popupSlug,
              name: popupName,
            },
            amount: data.amount ?? 0,
            currency: data.currency ?? "USD",
            products: productsToSend,
          }
          trackMetaPurchase(purchasePayload)
          trackGAPurchase(purchasePayload)
          trackPortalTelemetry("checkout_completed")
        }
        toast.success(
          isEditing
            ? "Your passes have been updated successfully!"
            : "Payment completed successfully!",
        )
        if (isEditing) {
          toggleEditing(false)
        }
        paymentCompleteRef.current = true
        clearCart()
        await Promise.all([
          queryClient.invalidateQueries({
            queryKey: queryKeys.applications.mine(),
          }),
          queryClient.invalidateQueries({
            queryKey: queryKeys.payments.all,
          }),
          popupId
            ? queryClient.invalidateQueries({
                queryKey: queryKeys.purchases.byPopup(popupId),
              })
            : Promise.resolve(),
          // Defense-in-depth: the /passes view reads from the human-attendees
          // query too (via passesProvider), which embeds products per attendee.
          // Without this invalidation the page can render stale attendee data
          // even after purchases.byPopup refetches.
          popupId
            ? queryClient.invalidateQueries({
                queryKey: queryKeys.attendees.byHumanPopup(popupId),
              })
            : Promise.resolve(),
          popupId
            ? queryClient.invalidateQueries({
                queryKey: queryKeys.salesFlows.portalUpsale(popupId),
              })
            : Promise.resolve(),
        ])
        if (popupSlug) {
          // Approved-on-create only happens when the cart was zero-amount and
          // SimpleFI was bypassed (paid flows return status=pending + a
          // checkout_url and never hit this branch). Edits are adjustments,
          // not ceremonies — keep those landing on /passes. For everything
          // else, the thank-you page provides closure and confirms that the
          // email was sent, matching the open-ticketing zero-amount path.
          if (isEditing) {
            router.replace(`/portal/${popupSlug}/passes`)
          } else if (
            (submitMode === "open-ticketing" || submitMode === "application") &&
            data.redirect_url
          ) {
            // SimpleFI was bypassed, so follow the same backend-resolved
            // destination the provider would have used for a paid purchase.
            navigateBrowser(data.redirect_url)
          } else {
            const qs = paymentId ? `?payment_id=${paymentId}` : ""
            router.replace(`/checkout/${popupSlug}/thank-you${qs}`)
          }
        } else {
          // Fallback when slug is unavailable: keep the legacy success step
          // so the success state is at least visible.
          setCurrentStep("success")
        }
        setIsSubmitting(false)
        return { success: true }
      }

      setIsSubmitting(false)
      return { success: true }
    } catch (err: unknown) {
      const apiBody =
        err instanceof ApiError
          ? (err.body as Record<string, unknown> | null)
          : null

      // Machine-code branch: detail is an object carrying a .code field.
      // Checked before the string-detail coupon branch so structured errors
      // are never mis-classified by the startsWith("Coupon code") guard.
      if (
        apiBody !== null &&
        typeof apiBody?.detail === "object" &&
        apiBody.detail !== null
      ) {
        const detail = apiBody.detail as {
          code?: string
          redirect_url?: string
        }
        const dispatch = dispatchPaymentError(
          detail,
          submitMode,
          popupSlug,
          returnContext,
        )
        if (dispatch !== null) {
          const msg = t(dispatch.messageKey)
          if (dispatch.tone === "success") toast.success(msg)
          else {
            console.error("Payment failed:", err)
            trackPortalTelemetry("checkout_failed")
            toast.error(msg)
          }
          if (dispatch.blockResubmit) paymentCompleteRef.current = true
          if (dispatch.setPersistentError) setPromoError(msg)
          if (dispatch.navigate?.type === "href") {
            navigateBrowser(dispatch.navigate.url)
          } else if (dispatch.navigate?.type === "router-push") {
            router.push(dispatch.navigate.path)
          }
          setIsSubmitting(false)
          return dispatch.tone === "success"
            ? { success: true }
            : { success: false, error: msg }
        }
      }

      console.error("Payment failed:", err)
      trackPortalTelemetry("checkout_failed")

      // String-detail branch: coupon error and generic fallback.
      const apiDetailStr =
        apiBody !== null && typeof apiBody?.detail === "string"
          ? (apiBody.detail as string)
          : null
      if (apiDetailStr === POPUP_ENDED_READ_ONLY_DETAIL) {
        const errorMsg = t("checkout.popup_ended_error")
        setPromoError(errorMsg)
        toast.error(errorMsg)
        setIsSubmitting(false)
        return { success: false, error: errorMsg }
      }
      const isCouponError = apiDetailStr?.startsWith("Coupon code")
      if (isCouponError) {
        clearPromoCode()
        const errorMsg = t("checkout.coupon_no_longer_valid")
        setPromoError(errorMsg)
        toast.error(errorMsg)
        setIsSubmitting(false)
        return { success: false, error: errorMsg }
      }
      const errorMsg = t("checkout.payment_error")
      setPromoError(errorMsg)
      toast.error(errorMsg)
      setIsSubmitting(false)
      return { success: false, error: errorMsg }
    }
  }, [
    applicationId,
    buyerData,
    buyerIdentity,
    appCredit,
    checkoutMode,
    selectedPasses,
    merch,
    housing,
    accommodations,
    patron,
    selectedMealPlans,
    dynamicItems,
    promoCodeValid,
    promoCode,
    insurance,
    clearCart,
    clearPromoCode,
    isEditing,
    attendeePasses,
    toggleEditing,
    queryClient,
    setCurrentStep,
    setPromoError,
    paymentCompleteRef,
    popupId,
    popupSlug,
    salesFlowSlug,
    submitMode,
    returnContext,
    popupName,
    popupCurrency,
    catalogProducts,
    router,
    editPassesEnabled,
    isSubmitting,
    t,
    i18n.language,
    openCartMetaRef,
    flushOpenCartSave,
    previewMode,
    tenant?.ga_tracking_enabled,
    tenant?.ga_measurement_id,
  ])

  return { submitPayment, isSubmitting }
}
