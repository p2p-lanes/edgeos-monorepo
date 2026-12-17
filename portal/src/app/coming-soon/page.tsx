"use client"

import { expandThemeLayer } from "@edgeos/shared-theme"
import Image from "next/image"
import { useTranslation } from "react-i18next"
import { ThemeBackgroundLayer } from "@/components/ThemeBackgroundLayer"
import { imageOptimization } from "@/lib/image-optimization"
import { resolveThemeLogoUrl } from "@/lib/theme-logo"
import { getTenantThemeConfig } from "@/lib/theme-runtime"
import { useTenant } from "@/providers/tenantProvider"

export default function ComingSoonPage() {
  const { t } = useTranslation()
  const { tenant } = useTenant()
  // The palette and fonts are already on <html> from the server render; the
  // tenant's login backdrop dresses this pre-launch page too.
  const theme = expandThemeLayer(getTenantThemeConfig(tenant))
  const logoUrl = resolveThemeLogoUrl(theme, tenant?.logo_url)

  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center overflow-hidden bg-background px-6 py-12">
      <ThemeBackgroundLayer background={theme.backgrounds?.login} />
      <div className="relative flex w-full max-w-md flex-col items-center gap-8 text-center">
        {logoUrl && (
          <div className="relative h-16 w-48">
            <Image
              src={logoUrl}
              alt={tenant?.name ?? "Logo"}
              className="object-contain"
              fill
              sizes="192px"
              {...imageOptimization(logoUrl)}
            />
          </div>
        )}

        <div className="space-y-3">
          <h1
            data-edgeos-part="page-title"
            className="text-4xl font-bold tracking-tight text-foreground"
          >
            {t("comingSoon.title")}
          </h1>
          <p className="text-muted-foreground">{t("comingSoon.description")}</p>
        </div>
      </div>
    </div>
  )
}
