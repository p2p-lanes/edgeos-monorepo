"use client"

import { FileUploadProvider } from "@edgeos/shared-form-ui"
import { useRouter, useSearchParams } from "next/navigation"
import { useEffect, useMemo, useState } from "react"
import { useTranslation } from "react-i18next"
import { toast } from "sonner"
import type { ApplicationPortalPublic } from "@/client"
import {
  ApplicationCheckFailed,
  ApplicationUnavailable,
} from "@/components/Portal/ApplicationUnavailable"
import { Loader } from "@/components/ui/Loader"
import { compareOptionalDates } from "@/helpers/dates"
import { useApplicationEntryFlow } from "@/hooks/useApplicationEntryFlow"
import { useApplicationSchema } from "@/hooks/useApplicationSchema"
import { useApplicationsQuery } from "@/hooks/useGetApplications"
import { useHumanPopupAccess } from "@/hooks/useHumanPopupAccess"
import { usePortalPrimarySalesFlow } from "@/hooks/usePortalPrimarySalesFlow"
import {
  useFreshQueryResolution,
  useInitialQueryResolution,
} from "@/lib/initial-query-resolution"
import { isPopupEnded } from "@/lib/popup-status"
import { useApplication } from "@/providers/applicationProvider"
import { useCityProvider } from "@/providers/cityProvider"
import { useFileUpload } from "../events/lib/useFileUpload"
import { DynamicApplicationForm } from "./components/dynamic-application-form"
import { ExistingApplicationCard } from "./components/existing-application-card"
import { FormHeader } from "./components/form-header"
import { SectionSeparator } from "./components/section-separator"
import { resolvedApplicationDestination } from "./lib/resolvedApplicationDestination"
import { shouldRedirectToStatus } from "./lib/shouldRedirectToStatus"

/**
 * @param application The application selected for the current way in.
 *   Without it,
 *   someone holding two applications would resume editing whichever the
 *   provider picked, and could overwrite the wrong one
 *   (sdd/sales-flows-rediseno).
 */
function useFormInitData(application: ApplicationPortalPublic | null) {
  const { getCity, getPopups } = useCityProvider()
  const { applications } = useApplication()
  const city = getCity()
  const popups = getPopups()

  return useMemo(() => {
    if (!city || !applications) return { application: null, importSource: null }

    // If there's a draft/in-review for this popup, edit it
    if (application) {
      return { application, importSource: null }
    }

    // Otherwise, look for an accepted application from another popup to import
    const accepted = applications
      .filter((app) => app.status === "accepted" && app.popup_id !== city.id)
      .sort(
        (a, b) =>
          new Date(b.updated_at || "").getTime() -
          new Date(a.updated_at || "").getTime(),
      )

    // Prefer one from the most recent popup
    const sortedPopups = [...popups].sort((a, b) =>
      compareOptionalDates(a.end_date, b.end_date, "desc"),
    )

    for (const popup of sortedPopups) {
      const match = accepted.find((app) => app.popup_id === popup.id)
      if (match) return { application: null, importSource: match }
    }

    return { application: null, importSource: null }
  }, [city, applications, application, popups])
}

export default function FormPage() {
  const { t } = useTranslation()
  const { getCity } = useCityProvider()
  const { getRelevantApplication } = useApplication()
  const applicationsQuery = useApplicationsQuery()
  const city = getCity()
  const popupAccess = useHumanPopupAccess(city?.id ?? null)
  const primaryFlowQuery = usePortalPrimarySalesFlow(city?.slug)
  const router = useRouter()
  const searchParams = useSearchParams()
  // Older provider checkouts still return here. Forward them to the overview,
  // where the fee confirmation is shown alongside the application status.
  const [isReturnFromCheckout] = useState(() =>
    searchParams.has("checkout", "success"),
  )
  // Referral UUID carried from /r/{code} consumption page (REQ-GR-009)
  const referralId = searchParams.get("referral_id")

  // Which way into the gathering this form is for. Entry links carry a
  // readable flow slug; authenticated portal handoffs carry the internal id.
  // Both resolve to the id required by the application API.
  const flowIdentifier = searchParams.get("flow")
  const flowsQuery = useApplicationEntryFlow(city?.id, flowIdentifier)
  const selectedFlow = flowsQuery.data
  const applicationsLoading = useInitialQueryResolution(
    "applications",
    applicationsQuery,
  )
  // The gate is answered anew on every opening: a cached answer (an open
  // door that may have closed since) never shows the form, and a failed or
  // offline check shows a retry instead of it.
  const gate = useFreshQueryResolution(
    `application-flows:${city?.id ?? ""}:${flowIdentifier ?? ""}`,
    flowsQuery,
  )
  const flowsLoading = gate === "pending"
  const initialFlowsReady = gate === "ready"
  const selectedFlowId = initialFlowsReady ? (selectedFlow?.id ?? null) : null
  const hasTicketForPrimaryFlow =
    selectedFlowId != null &&
    selectedFlow?.slug === primaryFlowQuery.data?.flow_slug &&
    popupAccess.state === "allowed" &&
    (popupAccess.source === "attendee" || popupAccess.source === "payment")
  // Declared after the door, not before it: asking which application this
  // is without saying which way in used to answer with whichever came last.
  const application = selectedFlowId
    ? getRelevantApplication(selectedFlowId)
    : null

  const {
    data: schema,
    isPending: schemaPending,
    isLoadingError: schemaLoadingError,
  } = useApplicationSchema(city?.id, selectedFlowId)
  const { application: existingApp, importSource } =
    useFormInitData(application)

  const [showImport, setShowImport] = useState(false)
  const [importedData, setImportedData] =
    useState<ApplicationPortalPublic | null>(null)

  // Show import dialog when import source is found
  useEffect(() => {
    if (importSource && !existingApp) {
      setShowImport(true)
    }
  }, [importSource, existingApp])

  useEffect(() => {
    if (
      !initialFlowsReady ||
      !city ||
      selectedFlow === undefined ||
      selectedFlowId
    )
      return
    router.replace(`/portal/${city.slug}`)
  }, [city, initialFlowsReady, selectedFlow, router, selectedFlowId])

  // Resolved applications are no longer accessible from the form.
  // draft/pending_fee/in review stay editable so the applicant can still
  // finish, retry the fee payment, or update details while under review.
  useEffect(() => {
    if (isReturnFromCheckout && city && selectedFlowId) {
      router.replace(
        `/portal/${city.slug}?flow=${selectedFlowId}&checkout=success`,
      )
      return
    }
    if (!application || !shouldRedirectToStatus(application.status)) return
    router.replace(resolvedApplicationDestination(city?.slug, application))
  }, [application, city, isReturnFromCheckout, router, selectedFlowId])

  useEffect(() => {
    if (
      !hasTicketForPrimaryFlow ||
      isReturnFromCheckout ||
      !city ||
      !selectedFlowId
    )
      return
    router.replace(`/portal/${city.slug}/passes?flow=${selectedFlowId}`)
  }, [
    city,
    hasTicketForPrimaryFlow,
    isReturnFromCheckout,
    router,
    selectedFlowId,
  ])

  useEffect(() => {
    if (city?.takes_applications === false) {
      router.replace(`/portal/${city.slug}`)
    }
  }, [city, router])

  useEffect(() => {
    if (city && isPopupEnded(city)) {
      router.replace(`/portal/${city.slug}`)
    }
  }, [city, router])

  const { uploadFile } = useFileUpload()

  const handleImport = () => {
    if (importSource) {
      setImportedData(importSource)
      setShowImport(false)
      toast.success(t("application.import_success"))
    }
  }

  const handleCancelImport = () => {
    setShowImport(false)
  }

  if (applicationsLoading || flowsLoading || !city) {
    return <Loader />
  }

  if (gate === "failed" || gate === "offline") {
    return (
      <ApplicationCheckFailed
        offline={gate === "offline"}
        onRetry={() => void flowsQuery.refetch()}
      />
    )
  }

  if (applicationsQuery.isLoadingError) {
    return <ApplicationUnavailable />
  }

  if (!selectedFlow || !selectedFlowId || schemaPending) return <Loader />

  if (city.takes_applications === false) {
    return <Loader />
  }

  if (isPopupEnded(city)) {
    return <Loader />
  }

  if (hasTicketForPrimaryFlow && !isReturnFromCheckout) return <Loader />

  // Resolved applications never render the form. The effect above
  // redirects to the portal home; show a loader meanwhile so it does not
  // flash. Same check as the effect, from the same function.
  if (shouldRedirectToStatus(application?.status)) {
    return <Loader />
  }

  // Do not flash the form while forwarding a legacy fee-success link.
  if (isReturnFromCheckout) return <Loader />

  if (schemaLoadingError || !schema) return <ApplicationUnavailable />

  // Determine which data to pre-fill:
  // 1. Existing draft/in-review for this popup
  // 2. Imported data from accepted app in another popup
  const prefillData = existingApp ?? importedData

  return (
    <main className="container py-6 md:py-12 mb-8 px-4 sm:px-8 md:px-12">
      {showImport && importSource && (
        <ExistingApplicationCard
          onImport={handleImport}
          onCancel={handleCancelImport}
          data={importSource}
        />
      )}
      <div className="space-y-8">
        <FormHeader />
        <SectionSeparator />
      </div>
      <FileUploadProvider value={uploadFile}>
        <DynamicApplicationForm
          key={`${selectedFlowId}:${existingApp?.id ?? importedData?.id ?? "new"}`}
          schema={schema}
          existingApplication={prefillData}
          popup={{
            ...city,
            requires_application_fee: selectedFlow.requires_application_fee,
            application_fee_amount: selectedFlow.application_fee_amount,
            application_layout: selectedFlow.application_layout,
          }}
          referralId={referralId}
          salesFlowId={selectedFlowId}
        />
      </FileUploadProvider>
    </main>
  )
}
