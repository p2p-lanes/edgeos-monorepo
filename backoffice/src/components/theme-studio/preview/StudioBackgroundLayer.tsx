import {
  buildAmbientGradient,
  buildTextureBackground,
  clampPercent,
  isSafeMediaUrl,
  type SurfaceBackground,
} from "@edgeos/shared-theme"
import type { CSSProperties } from "react"
import { cn } from "@/lib/utils"

const FOCAL_POINT = /^\d{1,3}(\.\d+)?% \d{1,3}(\.\d+)?%$/

export function StudioBackgroundLayer({
  background,
  className,
}: {
  background?: SurfaceBackground | null
  className?: string
}) {
  const type = background?.type
  if (!background || !type || type === "none") return null

  const baseClass = cn("pointer-events-none absolute inset-0", className)

  if (type === "solid") {
    if (!background.color) return null
    return (
      <div
        aria-hidden="true"
        data-edgeos-part="background-layer"
        className={baseClass}
        style={{ backgroundColor: background.color }}
      />
    )
  }

  if (type === "gradient") {
    return (
      <div
        aria-hidden="true"
        data-edgeos-part="background-layer"
        className={baseClass}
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
        className={baseClass}
        style={{
          ...texture,
          opacity: clampPercent(background.texture_opacity, 15) / 100,
        }}
      />
    )
  }

  if (type === "media") {
    if (!background.media_url || !isSafeMediaUrl(background.media_url)) {
      return null
    }
    const objectPosition =
      background.focal_point && FOCAL_POINT.test(background.focal_point)
        ? background.focal_point
        : "50% 50%"
    const blur =
      typeof background.blur_px === "number" && background.blur_px > 0
        ? Math.min(background.blur_px, 24)
        : 0
    const mediaStyle: CSSProperties = {
      objectPosition,
      ...(blur ? { filter: `blur(${blur}px)`, transform: "scale(1.05)" } : {}),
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
        className={cn(baseClass, "overflow-hidden")}
      >
        {isVideo ? (
          <video
            src={background.media_url}
            className="h-full w-full object-cover"
            style={mediaStyle}
            autoPlay
            loop
            muted
            playsInline
          />
        ) : (
          <img
            src={background.media_url}
            alt=""
            className="h-full w-full object-cover"
            style={mediaStyle}
          />
        )}
        {background.overlay_color && overlayOpacity > 0 && (
          <div
            className="absolute inset-0"
            style={{
              backgroundColor: background.overlay_color,
              opacity: overlayOpacity,
            }}
          />
        )}
        {background.overlay_vignette && (
          <div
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
