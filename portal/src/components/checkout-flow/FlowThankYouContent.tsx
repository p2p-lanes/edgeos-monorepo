"use client"

import {
  isSafeMediaUrl,
  mergeThemeConfigs,
  type ThemeConfig,
} from "@edgeos/shared-theme"
import { CheckCircle, Clock, Home, Ticket } from "lucide-react"
import Image from "next/image"
import { useParams, useRouter, useSearchParams } from "next/navigation"
import { type CSSProperties, useMemo } from "react"
import { useTranslation } from "react-i18next"
import { useCheckoutRuntime } from "@/app/checkout/[popupSlug]/hooks/useCheckoutRuntime"
import {
  decodeOrderData,
  interpolate,
} from "@/app/checkout/[popupSlug]/thank-you/orderData"
import { ThemeBackgroundLayer } from "@/components/ThemeBackgroundLayer"
import { Button } from "@/components/ui/button"
import { usePaymentReturnConfirmation } from "@/hooks/checkout/usePaymentReturnConfirmation"
import { getRegistryIcon } from "@/lib/checkoutStepIcons"
import { imageOptimization } from "@/lib/image-optimization"
import { readThankYouConfig } from "@/lib/thank-you-config"
import { useTenant } from "@/providers/tenantProvider"
import { useResolvedTheme } from "@/providers/themeProvider"
import FaviconOverride from "./FaviconOverride"

type FlowThankYouContentProps = {
  context: "direct" | "portal"
}

export function FlowThankYouContent({ context }: FlowThankYouContentProps) {
  return context === "portal" ? (
    <PortalThankYouContent />
  ) : (
    <ThankYouContent context="direct" />
  )
}

function PortalThankYouContent() {
  const params = useParams<{ popupSlug: string }>()
  const searchParams = useSearchParams()
  const confirmation = usePaymentReturnConfirmation(
    searchParams.get("payment_id"),
    params.popupSlug,
  )
  return <ThankYouContent context="portal" confirmation={confirmation} />
}

function ThankYouContent({
  context,
  confirmation,
}: FlowThankYouContentProps & {
  confirmation?: ReturnType<typeof usePaymentReturnConfirmation>
}) {
  const { t } = useTranslation()
  const router = useRouter()
  const params = useParams<{ popupSlug: string }>()
  const searchParams = useSearchParams()
  const { tenant } = useTenant()
  const flowSlug = searchParams.get("flow") || "checkout"
  const { data: runtime } = useCheckoutRuntime(params.popupSlug, { flowSlug })
  const popup = runtime?.popup as { favicon_url?: string | null } | undefined
  // The runtime's theme is the backend-resolved tenant -> gathering -> flow
  // stack; without it (still loading, or no flow) the page falls back to the
  // document theme the portal already applies.
  const documentTheme = useResolvedTheme()
  const runtimeTheme = runtime?.theme_config as ThemeConfig | null | undefined
  const effectiveTheme = useMemo(
    () => (runtimeTheme ? mergeThemeConfigs(runtimeTheme) : documentTheme),
    [runtimeTheme, documentTheme],
  )
  const theme = useMemo(
    () => readThankYouConfig(effectiveTheme.thank_you),
    [effectiveTheme],
  )
  const order = useMemo(
    () => decodeOrderData(searchParams.get("data")),
    [searchParams],
  )

  const vars: Record<string, string | undefined> = {
    first_name: order?.first_name,
    amount_total:
      order?.amount_total === undefined
        ? undefined
        : String(order.amount_total),
    currency: order?.currency,
    order_id: order?.order_id,
  }
  const confirmed = !confirmation || confirmation.state === "approved"
  const title = !confirmed
    ? t(`portalThankYou.${confirmation.state}_title`)
    : theme.title
      ? interpolate(theme.title, vars)
      : t(
          context === "portal"
            ? "portalThankYou.title"
            : "openCheckout.thank_you_title",
        )
  const description = !confirmed
    ? t(`portalThankYou.${confirmation.state}_description`)
    : theme.description
      ? interpolate(theme.description, vars)
      : t(
          context === "portal"
            ? "portalThankYou.description"
            : "openCheckout.thank_you_description",
        )
  const backgroundImageUrl = isSafeMediaUrl(theme.backgroundImageUrl)
    ? theme.backgroundImageUrl
    : undefined
  const outerStyle: CSSProperties =
    !backgroundImageUrl && theme.backgroundColor
      ? { backgroundColor: theme.backgroundColor }
      : {}
  const showSummary =
    Boolean(theme.showOrderSummary) && (order?.items?.length ?? 0) > 0
  const defaultCtaShow =
    context === "portal" || tenant?.landing_mode !== "checkout"
  const ctaShow = theme.ctaShow ?? defaultCtaShow
  const ctaLabel = theme.ctaLabel
    ? interpolate(theme.ctaLabel, vars)
    : t(
        context === "portal"
          ? "portalThankYou.passes_cta"
          : "openCheckout.thank_you_cta",
      )
  const defaultCtaUrl =
    context === "portal"
      ? `/portal/${params.popupSlug}/passes`
      : `/portal/${params.popupSlug}`
  // Only http(s) and site-relative links: the URL comes from theme config.
  const customCtaUrl = isSafeMediaUrl(theme.ctaUrl) ? theme.ctaUrl : undefined
  const ctaUrl = customCtaUrl || defaultCtaUrl
  const iconUrl = isSafeMediaUrl(theme.iconUrl) ? theme.iconUrl : undefined
  const ConfirmedIcon = getRegistryIcon(theme.iconName) ?? CheckCircle

  return (
    <section
      data-screen="thank-you"
      className="relative flex min-h-full w-full items-center justify-center overflow-hidden bg-background px-6 py-12"
      style={outerStyle}
    >
      <ThemeBackgroundLayer
        background={effectiveTheme.backgrounds?.thank_you}
      />
      {backgroundImageUrl && (
        <Image
          src={backgroundImageUrl}
          alt=""
          fill
          priority
          sizes="100vw"
          className="object-cover"
          {...imageOptimization(backgroundImageUrl)}
        />
      )}
      <FaviconOverride url={popup?.favicon_url ?? null} />
      <div
        className="relative w-full max-w-xl rounded-2xl border bg-card p-8 text-center shadow-sm sm:p-12"
        style={theme.textColor ? { color: theme.textColor } : {}}
      >
        {(theme.iconShow ?? true) && (
          <div
            data-thank-you-icon=""
            className={`mx-auto mb-4 flex size-16 items-center justify-center overflow-hidden rounded-full ${confirmed ? "bg-emerald-100 text-emerald-600" : "bg-muted text-muted-foreground"}`}
            style={
              theme.iconColor
                ? { color: theme.iconColor }
                : theme.accentColor
                  ? { color: theme.accentColor }
                  : {}
            }
          >
            {confirmed && iconUrl ? (
              // Plain <img>: admin-picked icons come from arbitrary hosts.
              // biome-ignore lint/performance/noImgElement: arbitrary tenant media host
              <img
                src={iconUrl}
                alt=""
                className="size-10 object-contain"
                decoding="async"
              />
            ) : confirmed ? (
              <ConfirmedIcon className="size-9" aria-hidden="true" />
            ) : (
              <Clock className="size-9" aria-hidden="true" />
            )}
          </div>
        )}
        <h1
          data-edgeos-part="page-title"
          className="text-3xl font-semibold tracking-tight"
        >
          {title}
        </h1>
        <p
          className="mx-auto mt-3 max-w-lg text-sm text-muted-foreground"
          aria-live="polite"
        >
          {description}
        </p>

        {confirmation && !confirmed && (
          <div className="mt-4">
            {confirmation.state !== "checking" && (
              <Button
                variant="outline"
                disabled={confirmation.isFetching}
                onClick={() => {
                  void confirmation.retry()
                }}
              >
                {t("portalThankYou.retry")}
              </Button>
            )}
          </div>
        )}

        {showSummary && (
          <div className="mt-6 rounded-xl border bg-background/50 p-4 text-left text-sm">
            <p className="mb-2 font-medium">
              {t("openCheckout.thank_you_order_summary")}
            </p>
            <ul className="space-y-1">
              {order?.items?.map((item, idx) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: read-only snapshot preserves backend order
                <li key={idx} className="flex justify-between">
                  <span>{item.title}</span>
                  <span className="text-muted-foreground">×{item.qty}</span>
                </li>
              ))}
            </ul>
            {order?.amount_total !== undefined && (
              <div className="mt-3 flex justify-between border-t pt-3 font-semibold">
                <span>{t("openCheckout.thank_you_total")}</span>
                <span>
                  {order.amount_total} {order.currency}
                </span>
              </div>
            )}
          </div>
        )}

        {ctaShow && (
          <Button
            className="mt-8"
            onClick={() => {
              if (customCtaUrl) window.location.href = customCtaUrl
              else router.push(ctaUrl)
            }}
            style={
              theme.accentColor ? { backgroundColor: theme.accentColor } : {}
            }
          >
            {!customCtaUrl &&
              (context === "portal" ? (
                <Ticket className="size-4" aria-hidden="true" />
              ) : (
                <Home className="size-4" aria-hidden="true" />
              ))}
            {ctaLabel}
          </Button>
        )}
      </div>
    </section>
  )
}
