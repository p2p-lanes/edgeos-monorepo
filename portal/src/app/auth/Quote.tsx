"use client"

import {
  hasVisibleSurfaceBackground,
  isSafeMediaUrl,
  type SurfaceBackground,
} from "@edgeos/shared-theme"
import Image from "next/image"
import { ThemeBackgroundLayer } from "@/components/ThemeBackgroundLayer"
import { imageOptimization } from "@/lib/image-optimization"
import { resolveThemeLogoUrl } from "@/lib/theme-logo"
import { useTenant } from "@/providers/tenantProvider"
import { useResolvedTheme } from "@/providers/themeProvider"

function safeUrl(url: string | null | undefined): string | null {
  const trimmed = url?.trim()
  return trimmed && isSafeMediaUrl(trimmed) ? trimmed : null
}

/** Brand panel of the split login: the theme's login background when one is
 *  configured, otherwise the tenant's cover image. */
export default function Quote({
  background,
}: {
  background?: SurfaceBackground | null
} = {}) {
  const { tenant } = useTenant()
  const theme = useResolvedTheme()
  const hasThemeBackground = hasVisibleSurfaceBackground(background)
  // Organization icon, then the theme's branding logo, then its favicon.
  const badgeUrl =
    safeUrl(tenant?.icon_url) ??
    resolveThemeLogoUrl(theme) ??
    safeUrl(theme.branding?.favicon_url)

  return (
    <div className="hidden md:flex md:w-1/2 relative p-8 items-center justify-center bg-muted overflow-hidden">
      {hasThemeBackground && <ThemeBackgroundLayer background={background} />}
      {!hasThemeBackground && tenant?.image_url && (
        <Image
          src={tenant.image_url}
          alt=""
          fill
          priority
          sizes="50vw"
          className="object-cover"
          {...imageOptimization(tenant.image_url)}
        />
      )}
      {/* Only a real mark goes over the organizer's artwork: with no icon,
          branding logo or favicon there is no badge at all, rather than an
          empty placeholder box. */}
      {badgeUrl && (
        <div className="absolute top-8 left-8">
          <Image
            src={badgeUrl}
            alt={tenant?.name ?? "Icon"}
            width={100}
            height={40}
            // The 100x40 box is fixed, so without `object-contain` the browser
            // stretches whatever the tenant uploaded to exactly that ratio.
            className="h-10 w-[100px] object-contain"
            priority
            {...imageOptimization(badgeUrl)}
          />
        </div>
      )}
      {!hasThemeBackground && !tenant?.image_url && (
        <svg
          aria-hidden="true"
          className="size-24 text-muted-foreground"
          fill="none"
          viewBox="0 0 24 24"
          stroke="currentColor"
          strokeWidth={1}
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="m2.25 15.75 5.159-5.159a2.25 2.25 0 0 1 3.182 0l5.159 5.159m-1.5-1.5 1.409-1.409a2.25 2.25 0 0 1 3.182 0l2.909 2.909M3.75 21h16.5A2.25 2.25 0 0 0 22.5 18.75V5.25A2.25 2.25 0 0 0 20.25 3H3.75A2.25 2.25 0 0 0 1.5 5.25v13.5A2.25 2.25 0 0 0 3.75 21Zm16.5-13.5h.008v.008h-.008V7.5Zm0 0a1.125 1.125 0 1 0-2.25 0 1.125 1.125 0 0 0 2.25 0Z"
          />
        </svg>
      )}
    </div>
  )
}
