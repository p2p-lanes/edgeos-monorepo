"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect } from "react"
import { useTranslation } from "react-i18next"
import CheckoutPageClient from "@/app/checkout/[popupSlug]/CheckoutPageClient"
import { TicketSalesComingSoon } from "@/components/checkout-flow/TicketSalesComingSoon"
import { Loader } from "@/components/ui/Loader"
import { useApplicationEntryFlow } from "@/hooks/useApplicationEntryFlow"
import { useHumanPopupAccess } from "@/hooks/useHumanPopupAccess"
import { usePortalDirectSalesFlows } from "@/hooks/usePortalDirectSalesFlows"
import { usePortalPrimarySalesFlow } from "@/hooks/usePortalPrimarySalesFlow"
import { usePortalSalesFlows } from "@/hooks/usePortalSalesFlows"
import { usePortalUpsaleFlows } from "@/hooks/usePortalUpsaleFlows"
import { resolvePortalFlowSlug } from "@/lib/portal-sales-flows"
import { useApplication } from "@/providers/applicationProvider"
import { ApplicationShopCheckout } from "./ApplicationShopCheckout"

interface ShopCheckoutContentProps {
  popupId: string | undefined
  popupSlug: string
  flowSlug: string
  returnContext?: "direct" | "portal"
}

export function ShopCheckoutContent({
  popupId,
  popupSlug,
  flowSlug,
  returnContext = "portal",
}: ShopCheckoutContentProps) {
  const { t } = useTranslation()
  const router = useRouter()
  const applicationQuery = usePortalSalesFlows(popupId)
  const directQuery = usePortalDirectSalesFlows(popupId)
  const upsaleQuery = usePortalUpsaleFlows(popupId)
  const primaryFlowQuery = usePortalPrimarySalesFlow(popupSlug)
  const popupAccess = useHumanPopupAccess(popupId)
  const application = applicationQuery.data ?? []
  const direct = directQuery.data ?? []
  const upsale = upsaleQuery.data ?? []
  const flows = [...application, ...direct, ...upsale]
  const collectionsLoading =
    applicationQuery.isLoading || directQuery.isLoading || upsaleQuery.isLoading
  const listedSlug = resolvePortalFlowSlug(flowSlug, flows)
  // Discovery excludes unlisted flows. Resolve an explicitly addressed
  // application separately, retaining the server's tenant/type/status gates.
  const needsEntry = !collectionsLoading && !listedSlug
  const entryQuery = useApplicationEntryFlow(
    needsEntry ? popupId : undefined,
    flowSlug,
  )
  const explicitEntry = needsEntry ? entryQuery.data : null
  const canonicalSlug = listedSlug ?? explicitEntry?.slug ?? null
  const applicationFlow =
    application.find((item) => item.slug === canonicalSlug) ?? explicitEntry
  const resolvingEntry = needsEntry && entryQuery.isLoading
  const entryError = needsEntry && entryQuery.isError
  const { getRelevantApplication } = useApplication()
  const currentApplication = getRelevantApplication(applicationFlow?.id)
  const isApplicationApproved = currentApplication?.status === "accepted"
  // A ticket opens the primary flow only for holders without an application
  // of their own on it. An application under review or rejected would be the
  // one checkout pays with, and payment refuses anything not accepted.
  const ticketHasPrimaryFlowAccess =
    (!currentApplication || isApplicationApproved) &&
    primaryFlowQuery.data?.flow_slug === canonicalSlug &&
    popupAccess.state === "allowed" &&
    (popupAccess.source === "attendee" || popupAccess.source === "payment")
  const isApprovalPending =
    applicationFlow &&
    !isApplicationApproved &&
    (primaryFlowQuery.isLoading || popupAccess.state === "loading")
  useEffect(() => {
    if (
      collectionsLoading ||
      resolvingEntry ||
      entryError ||
      canonicalSlug === flowSlug
    )
      return
    router.replace(
      canonicalSlug
        ? `/portal/${popupSlug}/shop/${canonicalSlug}${returnContext === "direct" ? "?return_context=direct" : ""}`
        : `/portal/${popupSlug}`,
    )
  }, [
    canonicalSlug,
    collectionsLoading,
    resolvingEntry,
    entryError,
    flowSlug,
    popupSlug,
    returnContext,
    router,
  ])

  if (entryError) {
    return (
      <section className="mx-auto max-w-md p-6 text-center">
        <p role="alert">{t("checkout.config_load_error")}</p>
        <button type="button" onClick={() => void entryQuery.refetch()}>
          {t("checkout.config_retry")}
        </button>
      </section>
    )
  }

  if (!canonicalSlug || (collectionsLoading && canonicalSlug !== flowSlug)) {
    return <Loader />
  }

  if (isApprovalPending) return <Loader />

  if (
    applicationFlow &&
    !isApplicationApproved &&
    !ticketHasPrimaryFlowAccess
  ) {
    return (
      <section className="mx-auto max-w-5xl p-6">
        <h1 className="text-2xl font-semibold">
          {t("shop.approval_required_title")}
        </h1>
        <p className="mt-2 text-sm text-muted-foreground">
          {t("shop.approval_required_description")}
        </p>
        <Link
          href={`/portal/${popupSlug}?flow=${applicationFlow.id}`}
          className="mt-6 inline-flex text-sm font-medium text-primary hover:underline"
        >
          {t("shop.approval_required_cta")}
        </Link>
      </section>
    )
  }

  // Accepted, but the organiser has not opened sales on this way in yet. The
  // backend refuses the purchase anyway; this shows their message instead.
  if (applicationFlow?.ticket_sales_status === "coming_soon") {
    return (
      <TicketSalesComingSoon
        title={applicationFlow.coming_soon_title}
        message={applicationFlow.coming_soon_message}
        backHref={`/portal/${popupSlug}/passes?flow=${applicationFlow.slug}`}
      />
    )
  }

  if (applicationFlow) {
    return (
      <ApplicationShopCheckout
        flowId={applicationFlow.id}
        flowSlug={applicationFlow.slug}
        popupSlug={popupSlug}
        themeConfig={applicationFlow.theme_config}
        returnContext={returnContext}
      />
    )
  }

  return (
    <div className="min-h-full">
      <CheckoutPageClient
        popupSlug={popupSlug}
        flowSlug={canonicalSlug ?? flowSlug}
        showQuoteStatus
        returnContext="portal"
      />
    </div>
  )
}
