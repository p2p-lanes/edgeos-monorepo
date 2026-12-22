"use client"

import {
  buildAmbientGradient,
  buildTextureBackground,
  clampPercent,
  isSafeMediaUrl,
  type SurfaceBackground,
} from "@edgeos/shared-theme"
import { type CSSProperties, useSyncExternalStore } from "react"
import { cn } from "@/lib/utils"

const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)"

function subscribeReducedMotion(callback: () => void): () => void {
  if (typeof window === "undefined" || !window.matchMedia) return () => {}
  const media = window.matchMedia(REDUCED_MOTION_QUERY)
  media?.addEventListener?.("change", callback)
  return () => media?.removeEventListener?.("change", callback)
}

function usePrefersReducedMotion(): boolean {
  return useSyncExternalStore(
    subscribeReducedMotion,
    () =>
      typeof window !== "undefined" && window.matchMedia
        ? (window.matchMedia(REDUCED_MOTION_QUERY)?.matches ?? false)
        : false,
    () => false,
  )
}

const FOCAL_POINT = /^\d{1,3}(\.\d+)?% \d{1,3}(\.\d+)?%$/

const LAYER_CLASS = "pointer-events-none absolute inset-0"

/**
 * Paints a theme surface background (`theme.backgrounds.portal`, `.login`…)
 * as an absolutely positioned, non-interactive layer. Place it as the first
 * child of a `relative` container and keep content above it (`relative z-10`
 * or later in source order with its own stacking context).
 */
export function ThemeBackgroundLayer({
  background,
  className,
}: {
  background?: SurfaceBackground | null
  className?: string
}) {
  const reducedMotion = usePrefersReducedMotion()
  const type = background?.type
  if (!background || !type || type === "none") return null

  if (type === "solid") {
    if (!background.color) return null
    return (
      <div
        aria-hidden="true"
        data-edgeos-part="background-layer"
        data-theme-background="solid"
        className={cn(LAYER_CLASS, className)}
        style={{ backgroundColor: background.color }}
      />
    )
  }

  if (type === "gradient") {
    return (
      <div
        aria-hidden="true"
        data-edgeos-part="background-layer"
        data-theme-background="gradient"
        className={cn(LAYER_CLASS, className)}
        style={{
          backgroundImage: buildAmbientGradient(
            background.gradient_preset ?? "aurora",
            background.gradient_intensity,
          ),
        }}
      />
    )
  }

  if (type === "texture") {
    if (!background.texture) return null
    const texture = buildTextureBackground(background.texture, {
      tint: background.texture_tint,
      scale: background.texture_scale,
    })
    return (
      <div
        aria-hidden="true"
        data-edgeos-part="background-layer"
        data-theme-background="texture"
        className={cn(LAYER_CLASS, className)}
        style={{
          ...texture,
          opacity: clampPercent(background.texture_opacity, 15) / 100,
        }}
      />
    )
  }

  if (type === "media") {
    const mediaUrl = background.media_url?.trim()
    if (!mediaUrl || !isSafeMediaUrl(mediaUrl)) return null
    const objectPosition =
      background.focal_point && FOCAL_POINT.test(background.focal_point)
        ? background.focal_point
        : "50% 50%"
    const blur =
      typeof background.blur_px === "number" && background.blur_px > 0
        ? Math.min(background.blur_px, 40)
        : 0
    const mediaStyle: CSSProperties = {
      objectPosition,
      ...(blur ? { filter: `blur(${blur}px)`, transform: "scale(1.04)" } : {}),
      ...(background.blend_mode && background.blend_mode !== "normal"
        ? { mixBlendMode: background.blend_mode }
        : {}),
    }
    const isVideo = background.media_type === "video"
    const overlayOpacity = clampPercent(background.overlay_opacity, 0) / 100

    return (
      <div
        aria-hidden="true"
        data-edgeos-part="background-layer"
        data-theme-background="media"
        className={cn(LAYER_CLASS, "overflow-hidden", className)}
      >
        {isVideo && !reducedMotion ? (
          <video
            data-theme-background-media="video"
            className="size-full object-cover"
            style={mediaStyle}
            src={mediaUrl}
            autoPlay
            loop
            muted
            playsInline
          />
        ) : isVideo ? null : (
          // Plain <img>: tenant media comes from arbitrary hosts that
          // next/image would have to allow-list.
          // biome-ignore lint/performance/noImgElement: arbitrary tenant media host
          <img
            data-theme-background-media="image"
            className="size-full object-cover"
            style={mediaStyle}
            src={mediaUrl}
            alt=""
            decoding="async"
          />
        )}
        {background.overlay_color && overlayOpacity > 0 && (
          <div
            data-theme-background-scrim=""
            className="absolute inset-0"
            style={{
              backgroundColor: background.overlay_color,
              opacity: overlayOpacity,
            }}
          />
        )}
        {background.overlay_vignette && (
          <div
            data-theme-background-vignette=""
            className="absolute inset-0"
            style={{
              backgroundImage:
                "radial-gradient(ellipse at center, transparent 45%, rgb(0 0 0 / 0.45) 100%)",
            }}
          />
        )}
      </div>
    )
  }

  return null
}

export default ThemeBackgroundLayer
