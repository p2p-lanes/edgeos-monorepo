"use client"

import { useTranslation } from "react-i18next"
import { Button } from "@/components/ui/button"

export function ApplicationUnavailable() {
  const { t } = useTranslation()

  return (
    <main className="container py-6 md:py-12 mb-8 px-8 md:px-12 text-foreground">
      <div className="text-center space-y-4">
        <h2 className="text-2xl font-bold">{t("application.unavailable")}</h2>
        <p className="text-heading-secondary">
          {t("application.unavailable_description")}
        </p>
      </div>
    </main>
  )
}

/**
 * The application gate could not be checked for this visit (a failed
 * request, or no network). The form is never shown from a cached answer.
 */
export function ApplicationCheckFailed({
  offline,
  onRetry,
}: {
  offline: boolean
  onRetry: () => void
}) {
  const { t } = useTranslation()

  return (
    <main className="container py-6 md:py-12 mb-8 px-8 md:px-12 text-foreground">
      <div className="text-center space-y-4">
        <h2 className="text-2xl font-bold">{t("application.check_failed")}</h2>
        <p className="text-heading-secondary">
          {t(
            offline
              ? "application.check_offline_description"
              : "application.check_failed_description",
          )}
        </p>
        <Button type="button" variant="outline" onClick={onRetry}>
          {t("application.check_retry")}
        </Button>
      </div>
    </main>
  )
}
