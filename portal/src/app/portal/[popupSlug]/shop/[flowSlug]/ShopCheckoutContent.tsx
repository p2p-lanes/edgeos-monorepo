"use client"

import Link from "next/link"
import { useRouter } from "next/navigation"
import { useEffect } from "react"
import { useTranslation } from "react-i18next"
import CheckoutPageClient from "@/app/checkout/[popupSlug]/CheckoutPageClient"
import { TicketSalesComingSoon } from "@/components/checkout-flow/TicketSalesComingSoon"
import { Loader } from "@/components/ui/Loader"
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
  const canonicalSlug = resolvePortalFlowSlug(flowSlug, flows)
  const applicationFlow = application.find(
    (item) => item.slug === canonicalSlug,
  )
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
  const collectionsLoading =
    applicationQuery.isLoading || directQuery.isLoading || upsaleQuery.isLoading

  useEffect(() => {
    if (collectionsLoading || canonicalSlug === flowSlug) return
    router.replace(
      canonicalSlug
        ? `/portal/${popupSlug}/shop/${canonicalSlug}${returnContext === "direct" ? "?return_context=direct" : ""}`
        : `/portal/${popupSlug}`,
    )
  }, [
    canonicalSlug,
    collectionsLoading,
    flowSlug,
    popupSlug,
    returnContext,
    router,
  ])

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
