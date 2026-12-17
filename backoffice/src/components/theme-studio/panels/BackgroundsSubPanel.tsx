import {
  type BackgroundBlendMode,
  type BackgroundFillType,
  type BackgroundScale,
  buildAmbientGradient,
  buildTextureBackground,
  GRADIENT_PRESETS,
  hasVisibleSurfaceBackground,
  type SurfaceBackground,
  TEXTURE_DEFINITIONS,
} from "@edgeos/shared-theme"
import { RotateCcw } from "lucide-react"
import { useState } from "react"
import { Button } from "@/components/ui/button"
import { ImageUpload } from "@/components/ui/image-upload"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { Switch } from "@/components/ui/switch"
import { cn } from "@/lib/utils"
import { StudioColorField } from "../StudioColorField"
import { hasSectionOverride, resetSectionInLayer } from "../themeHelpers"
import type { BackgroundSurfaceKey, StudioInspectorContext } from "../types"
import type { ThemeHistorySetOptions } from "../useThemeHistory"
import { SectionHeader } from "./SectionHeader"

const SURFACES: { key: BackgroundSurfaceKey; label: string }[] = [
  { key: "portal", label: "Portal Canvas" },
  { key: "login", label: "Login Page" },
  { key: "hero", label: "Hero" },
  { key: "checkout", label: "Checkout" },
  { key: "thank_you", label: "Thank-You" },
]

const FILL_TYPES: { value: BackgroundFillType; label: string }[] = [
  { value: "none", label: "None" },
  { value: "solid", label: "Solid" },
  { value: "gradient", label: "Gradient" },
  { value: "texture", label: "Texture" },
  { value: "media", label: "Image / Video" },
]

const READABLE_SCRIM = {
  overlay_color: "#000000",
  overlay_opacity: 45,
  overlay_vignette: true,
}

const FOCAL_POINTS = [
  { label: "Top Left", value: "0% 0%" },
  { label: "Top Center", value: "50% 0%" },
  { label: "Top Right", value: "100% 0%" },
  { label: "Center Left", value: "0% 50%" },
  { label: "Center", value: "50% 50%" },
  { label: "Center Right", value: "100% 50%" },
  { label: "Bottom Left", value: "0% 100%" },
  { label: "Bottom Center", value: "50% 100%" },
  { label: "Bottom Right", value: "100% 100%" },
] as const

const BLEND_MODES: { value: BackgroundBlendMode; label: string }[] = [
  { value: "normal", label: "Normal" },
  { value: "multiply", label: "Multiply" },
  { value: "overlay", label: "Overlay" },
  { value: "soft-light", label: "Soft Light" },
  { value: "luminosity", label: "Luminosity" },
]

function isVideoUrl(url: string): boolean {
  return url.split("?")[0].split("#")[0].toLowerCase().endsWith(".mp4")
}

export function BackgroundsSubPanel({
  draft,
  effective,
  onChange,
}: StudioInspectorContext) {
  const [surface, setSurface] = useState<BackgroundSurfaceKey>("portal")

  const draftSurface = draft.backgrounds?.[surface]
  const effectiveSurface: SurfaceBackground = effective.backgrounds?.[
    surface
  ] ?? { type: "none" }
  const activeType: BackgroundFillType = effectiveSurface.type ?? "none"

  const updateSurface = (
    updater: (prev: SurfaceBackground) => SurfaceBackground | undefined,
    options?: ThemeHistorySetOptions,
  ) => {
    onChange((prev) => {
      const backgrounds = { ...(prev.backgrounds ?? {}) }
      const nextSurface = updater({ ...(backgrounds[surface] ?? {}) })
      if (!nextSurface) {
        delete backgrounds[surface]
      } else {
        backgrounds[surface] = nextSurface
      }
      return { ...prev, backgrounds }
    }, options)
  }

  const handleTypeChange = (type: BackgroundFillType) => {
    updateSurface((prev) => {
      if (type === "none") return { type: "none" }
      if (type === "solid") {
        return {
          type: "solid",
          color: prev.color ?? effective.colors?.background_color ?? "#f4f4f5",
        }
      }
      if (type === "gradient") {
        return {
          type: "gradient",
          gradient_preset: prev.gradient_preset ?? "aurora",
          gradient_intensity: prev.gradient_intensity ?? 28,
        }
      }
      if (type === "texture") {
        return {
          type: "texture",
          texture: prev.texture ?? "grain",
          texture_opacity: prev.texture_opacity ?? 14,
          texture_scale: prev.texture_scale ?? "md",
          texture_tint: prev.texture_tint ?? "#64748b",
        }
      }
      return {
        type: "media",
        media_url: prev.media_url,
        media_type: prev.media_type ?? "image",
        focal_point: prev.focal_point ?? "50% 50%",
        ...(prev.overlay_opacity == null
          ? READABLE_SCRIM
          : {
              overlay_color: prev.overlay_color,
              overlay_opacity: prev.overlay_opacity,
              overlay_vignette: prev.overlay_vignette,
            }),
        blur_px: prev.blur_px ?? 0,
        blend_mode: prev.blend_mode ?? "normal",
      }
    })
  }

  const previewPrimary = effective.colors?.primary_color ?? "#6366f1"
  const previewAccent = effective.colors?.accent_color ?? "#06b6d4"
  const previewSecondary = effective.colors?.secondary_color ?? "#e4e4e7"

  return (
    <div className="space-y-4">
      <SectionHeader
        title="Backgrounds & Textures"
        description="Layer gradients, SVG textures, or full-bleed media on each surface."
        hasOverride={hasSectionOverride(draft, "backgrounds")}
        onReset={() =>
          onChange((prev) => resetSectionInLayer(prev, "backgrounds"))
        }
      />

      {/* Surface Selector */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between gap-2">
          <Label className="text-xs font-medium">Surface</Label>
          {draftSurface && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-6 shrink-0 gap-1 whitespace-nowrap px-1.5 text-[11px] text-muted-foreground"
              onClick={() => updateSurface(() => undefined)}
            >
              <RotateCcw className="h-3 w-3" />
              Reset surface
            </Button>
          )}
        </div>
        <div className="flex flex-wrap gap-1.5">
          {SURFACES.map((item) => {
            const active = surface === item.key
            const configured = hasVisibleSurfaceBackground(
              effective.backgrounds?.[item.key],
            )
            return (
              <button
                key={item.key}
                type="button"
                aria-pressed={active}
                onClick={() => setSurface(item.key)}
                className={cn(
                  "inline-flex h-7 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 text-xs font-medium transition-colors",
                  active
                    ? "border-primary bg-primary/10 text-primary"
                    : "border-border text-muted-foreground hover:text-foreground",
                )}
              >
                <span>{item.label}</span>
                {configured && (
                  <span className="h-1.5 w-1.5 rounded-full bg-primary" />
                )}
              </button>
            )
          })}
        </div>
      </div>

      {/* Fill Type Selector */}
      <div className="space-y-1.5">
        <Label className="text-xs font-medium">Fill Type</Label>
        <div className="grid grid-cols-5 gap-1 rounded-md border bg-muted/30 p-0.5">
          {FILL_TYPES.map((item) => (
            <button
              key={item.value}
              type="button"
              aria-pressed={activeType === item.value}
              onClick={() => handleTypeChange(item.value)}
              className={cn(
                "h-7 min-w-0 truncate rounded-sm px-1 text-[10px] font-medium transition-colors @[320px]:text-[11px]",
                activeType === item.value
                  ? "bg-background text-foreground shadow-xs"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {item.label === "Image / Video" ? "Media" : item.label}
            </button>
          ))}
        </div>
      </div>

      <Separator />

      {activeType === "none" && (
        <p className="rounded-md border border-dashed p-4 text-center text-xs text-muted-foreground">
          No decorative background on this surface — uses the base canvas color.
        </p>
      )}

      {activeType === "solid" && (
        <StudioColorField
          label="Surface Fill Color"
          value={draftSurface?.color}
          fallback={effectiveSurface.color ?? "#f4f4f5"}
          onChange={(color, opts) =>
            updateSurface((prev) => ({ ...prev, type: "solid", color }), opts)
          }
          onReset={() =>
            updateSurface((prev) => {
              const next = { ...prev }
              delete next.color
              return next
            })
          }
        />
      )}

      {activeType === "gradient" && (
        <div
          className="space-y-3"
          style={
            {
              "--primary": previewPrimary,
              "--accent": previewAccent,
              "--secondary": previewSecondary,
            } as React.CSSProperties
          }
        >
          <Label className="text-xs font-medium">Ambient Gradient Preset</Label>
          <div className="grid grid-cols-2 gap-2">
            {GRADIENT_PRESETS.map((preset) => {
              const active =
                (effectiveSurface.gradient_preset ?? "aurora") === preset.id
              return (
                <button
                  key={preset.id}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    updateSurface((prev) => ({
                      ...prev,
                      type: "gradient",
                      gradient_preset: preset.id,
                      gradient_intensity: prev.gradient_intensity ?? 28,
                    }))
                  }
                  className={cn(
                    "min-w-0 overflow-hidden rounded-lg border text-left transition-all",
                    active
                      ? "border-primary ring-2 ring-primary/25"
                      : "border-border hover:border-foreground/30",
                  )}
                >
                  <div
                    className="h-12 w-full"
                    style={{
                      backgroundColor:
                        effective.colors?.background_color ?? "#09090f",
                      backgroundImage: buildAmbientGradient(
                        preset.id,
                        Math.max(40, effectiveSurface.gradient_intensity ?? 40),
                      ),
                    }}
                  />
                  <div className="min-w-0 p-2">
                    <div className="truncate text-[11px] font-medium">
                      {preset.label}
                    </div>
                    <div className="text-[10px] text-muted-foreground">
                      {preset.description}
                    </div>
                  </div>
                </button>
              )
            })}
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <Label
                htmlFor="gradient-intensity"
                className="text-xs font-medium"
              >
                Intensity
              </Label>
              <span className="font-mono text-[11px] text-muted-foreground">
                {Math.round(effectiveSurface.gradient_intensity ?? 28)}%
              </span>
            </div>
            <input
              id="gradient-intensity"
              type="range"
              min={5}
              max={85}
              step={1}
              value={effectiveSurface.gradient_intensity ?? 28}
              onChange={(e) =>
                updateSurface(
                  (prev) => ({
                    ...prev,
                    type: "gradient",
                    gradient_preset:
                      prev.gradient_preset ??
                      effectiveSurface.gradient_preset ??
                      "aurora",
                    gradient_intensity: Number(e.target.value),
                  }),
                  { mergeKey: `slider:bg:${surface}:gradient_intensity` },
                )
              }
              className="h-1.5 w-full cursor-pointer accent-primary"
            />
          </div>
        </div>
      )}

      {activeType === "texture" && (
        <div className="space-y-3">
          <Label className="text-xs font-medium">SVG Texture Pattern</Label>
          <div className="grid grid-cols-2 gap-2">
            {TEXTURE_DEFINITIONS.map((tex) => {
              const active = effectiveSurface.texture === tex.id
              const bgStyle = buildTextureBackground(tex.id, {
                tint: effectiveSurface.texture_tint ?? "#64748b",
                scale: "sm",
              })
              return (
                <button
                  key={tex.id}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    updateSurface((prev) => ({
                      ...prev,
                      type: "texture",
                      texture: tex.id,
                      texture_opacity:
                        prev.texture_opacity ?? tex.defaultOpacity,
                      texture_scale: prev.texture_scale ?? tex.defaultScale,
                      texture_tint: prev.texture_tint ?? "#64748b",
                    }))
                  }
                  className={cn(
                    "min-w-0 overflow-hidden rounded-lg border text-left transition-all",
                    active
                      ? "border-primary ring-2 ring-primary/25"
                      : "border-border hover:border-foreground/30",
                  )}
                >
                  <div
                    className="h-11 w-full border-b bg-muted/40"
                    style={bgStyle}
                  />
                  <div className="min-w-0 p-2">
                    <div className="truncate text-[11px] font-medium">
                      {tex.label}
                    </div>
                    <div className="text-[10px] text-muted-foreground">
                      {tex.description}
                    </div>
                  </div>
                </button>
              )
            })}
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <Label htmlFor="texture-opacity" className="text-xs font-medium">
                Opacity
              </Label>
              <span className="font-mono text-[11px] text-muted-foreground">
                {Math.round(effectiveSurface.texture_opacity ?? 14)}%
              </span>
            </div>
            <input
              id="texture-opacity"
              type="range"
              min={2}
              max={60}
              step={1}
              value={effectiveSurface.texture_opacity ?? 14}
              onChange={(e) =>
                updateSurface(
                  (prev) => ({
                    ...prev,
                    type: "texture",
                    texture:
                      prev.texture ?? effectiveSurface.texture ?? "grain",
                    texture_opacity: Number(e.target.value),
                  }),
                  { mergeKey: `slider:bg:${surface}:texture_opacity` },
                )
              }
              className="h-1.5 w-full cursor-pointer accent-primary"
            />
          </div>

          <div className="space-y-1.5">
            <Label className="text-xs font-medium">Pattern Scale</Label>
            <div className="grid grid-cols-3 gap-1 rounded-md border bg-muted/30 p-0.5">
              {(["sm", "md", "lg"] as readonly BackgroundScale[]).map((sc) => (
                <button
                  key={sc}
                  type="button"
                  aria-pressed={(effectiveSurface.texture_scale ?? "md") === sc}
                  onClick={() =>
                    updateSurface((prev) => ({
                      ...prev,
                      type: "texture",
                      texture:
                        prev.texture ?? effectiveSurface.texture ?? "grain",
                      texture_scale: sc,
                    }))
                  }
                  className={cn(
                    "h-7 rounded-sm text-xs font-medium uppercase transition-colors",
                    (effectiveSurface.texture_scale ?? "md") === sc
                      ? "bg-background text-foreground shadow-xs"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {sc}
                </button>
              ))}
            </div>
          </div>

          <StudioColorField
            label="Texture Tint"
            value={draftSurface?.texture_tint}
            fallback={effectiveSurface.texture_tint ?? "#64748b"}
            onChange={(tint, opts) =>
              updateSurface(
                (prev) => ({
                  ...prev,
                  type: "texture",
                  texture: prev.texture ?? effectiveSurface.texture ?? "grain",
                  texture_tint: tint,
                }),
                opts,
              )
            }
            onReset={() =>
              updateSurface((prev) => {
                const next = { ...prev }
                delete next.texture_tint
                return next
              })
            }
          />
        </div>
      )}

      {activeType === "media" && (
        <div className="space-y-3">
          <div className="space-y-1.5">
            <Label className="text-xs font-medium">Upload Image or MP4</Label>
            <ImageUpload
              accept="image+video"
              displayAspect={16 / 9}
              value={effectiveSurface.media_url ?? null}
              onChange={(url) =>
                updateSurface((prev) => ({
                  ...prev,
                  type: "media",
                  media_url: url ?? undefined,
                  media_type:
                    url && isVideoUrl(url)
                      ? "video"
                      : (prev.media_type ?? "image"),
                }))
              }
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="bg-media-url" className="text-xs font-medium">
              Direct Media URL
            </Label>
            <Input
              id="bg-media-url"
              type="url"
              placeholder="https://example.com/backdrop.jpg"
              value={
                draftSurface?.media_url ?? effectiveSurface.media_url ?? ""
              }
              onChange={(e) => {
                const url = e.target.value
                updateSurface((prev) => ({
                  ...prev,
                  type: "media",
                  media_url: url || undefined,
                  media_type: url && isVideoUrl(url) ? "video" : "image",
                }))
              }}
              className="h-8 text-xs"
            />
          </div>

          {/* 9-point Focal Point Grid */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <Label className="text-xs font-medium">Focal Point</Label>
              <span className="font-mono text-[11px] text-muted-foreground">
                {effectiveSurface.focal_point ?? "50% 50%"}
              </span>
            </div>
            <div className="grid w-24 grid-cols-3 gap-1 rounded-md border bg-muted/30 p-1.5">
              {FOCAL_POINTS.map((fp) => {
                const active =
                  (effectiveSurface.focal_point ?? "50% 50%") === fp.value
                return (
                  <button
                    key={fp.value}
                    type="button"
                    aria-label={fp.label}
                    aria-pressed={active}
                    title={fp.label}
                    onClick={() =>
                      updateSurface((prev) => ({
                        ...prev,
                        type: "media",
                        focal_point: fp.value,
                      }))
                    }
                    className={cn(
                      "flex h-6 w-6 items-center justify-center rounded-xs transition-colors",
                      active
                        ? "bg-primary text-primary-foreground"
                        : "bg-background hover:bg-muted",
                    )}
                  >
                    <span
                      className={cn(
                        "h-1.5 w-1.5 rounded-full",
                        active ? "bg-primary-foreground" : "bg-foreground/50",
                      )}
                    />
                  </button>
                )
              })}
            </div>
          </div>

          {(surface === "hero" ||
            surface === "login" ||
            surface === "portal") &&
            effectiveSurface.media_url &&
            (effectiveSurface.overlay_opacity ?? 0) < 30 && (
              <div className="flex min-w-0 flex-wrap items-center gap-2 rounded-md border border-amber-300 bg-amber-50 p-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100">
                <p className="min-w-0 flex-1 basis-40">
                  Low scrim opacity can make text hard to read over photos and
                  videos.
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-auto min-w-0 max-w-full whitespace-normal px-2 py-1 text-xs text-foreground"
                  onClick={() =>
                    updateSurface((prev) => ({
                      ...prev,
                      type: "media",
                      ...READABLE_SCRIM,
                    }))
                  }
                >
                  Improve readability
                </Button>
              </div>
            )}

          <StudioColorField
            label="Scrim Overlay Color"
            value={draftSurface?.overlay_color}
            fallback={effectiveSurface.overlay_color ?? "#000000"}
            onChange={(overlay_color, opts) =>
              updateSurface(
                (prev) => ({
                  ...prev,
                  type: "media",
                  overlay_color,
                }),
                opts,
              )
            }
            onReset={() =>
              updateSurface((prev) => {
                const next = { ...prev }
                delete next.overlay_color
                return next
              })
            }
          />

          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <Label
                htmlFor="media-scrim-opacity"
                className="text-xs font-medium"
              >
                Scrim Opacity
              </Label>
              <span className="font-mono text-[11px] text-muted-foreground">
                {Math.round(effectiveSurface.overlay_opacity ?? 0)}%
              </span>
            </div>
            <input
              id="media-scrim-opacity"
              type="range"
              min={0}
              max={90}
              step={1}
              value={effectiveSurface.overlay_opacity ?? 0}
              onChange={(e) =>
                updateSurface(
                  (prev) => ({
                    ...prev,
                    type: "media",
                    overlay_opacity: Number(e.target.value),
                  }),
                  { mergeKey: `slider:bg:${surface}:overlay_opacity` },
                )
              }
              className="h-1.5 w-full cursor-pointer accent-primary"
            />
          </div>

          <div className="flex items-center justify-between gap-2">
            <div className="min-w-0 flex-1">
              <Label htmlFor="media-vignette" className="text-xs font-medium">
                Edge Vignette
              </Label>
              <p className="text-[11px] leading-snug text-muted-foreground">
                Darken outer edges to frame centered content
              </p>
            </div>
            <Switch
              id="media-vignette"
              className="shrink-0"
              checked={Boolean(effectiveSurface.overlay_vignette)}
              onCheckedChange={(checked) =>
                updateSurface((prev) => ({
                  ...prev,
                  type: "media",
                  overlay_vignette: checked,
                }))
              }
            />
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <Label htmlFor="media-blur" className="text-xs font-medium">
                Backdrop Blur
              </Label>
              <span className="font-mono text-[11px] text-muted-foreground">
                {Math.round(effectiveSurface.blur_px ?? 0)}px
              </span>
            </div>
            <input
              id="media-blur"
              type="range"
              min={0}
              max={24}
              step={1}
              value={effectiveSurface.blur_px ?? 0}
              onChange={(e) =>
                updateSurface(
                  (prev) => ({
                    ...prev,
                    type: "media",
                    blur_px: Number(e.target.value),
                  }),
                  { mergeKey: `slider:bg:${surface}:blur_px` },
                )
              }
              className="h-1.5 w-full cursor-pointer accent-primary"
            />
          </div>

          <div className="space-y-1.5">
            <Label className="text-xs font-medium">Blend Mode</Label>
            <Select
              value={effectiveSurface.blend_mode ?? "normal"}
              onValueChange={(v) =>
                updateSurface((prev) => ({
                  ...prev,
                  type: "media",
                  blend_mode: v as BackgroundBlendMode,
                }))
              }
            >
              <SelectTrigger size="sm" className="h-8 w-full text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {BLEND_MODES.map((m) => (
                  <SelectItem key={m.value} value={m.value}>
                    {m.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
      )}
    </div>
  )
}
