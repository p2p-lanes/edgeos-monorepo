import {
  THEME_PRESETS,
  type ThemeConfig,
  type ThemePresetDefinition,
} from "@edgeos/shared-theme"
import { Check, Layers, RotateCcw } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import type { StudioInspectorContext } from "../types"

const CATEGORY_LABELS: Record<ThemePresetDefinition["category"], string> = {
  minimal: "Minimal",
  editorial: "Editorial",
  organic: "Organic",
  dark: "Dark",
  bold: "Bold",
  festival: "Festival",
}

export function PresetsPanel({
  draft,
  effective,
  onChange,
  scope,
}: StudioInspectorContext) {
  const activePresetId = draft.preset ?? effective.preset

  const applyPreset = (preset: ThemePresetDefinition) => {
    onChange((prev): ThemeConfig => {
      // Applying a preset sets the preset base and clears competing visual
      // overrides so the preset takes effect cleanly, while preserving
      // branding, thank-you copy, and checkout shell/skin choices.
      const next: ThemeConfig = {
        schema_version: 2,
        preset: preset.id,
      }
      if (prev.branding) next.branding = prev.branding
      if (prev.thank_you) next.thank_you = prev.thank_you
      if (prev.checkout_shell) next.checkout_shell = prev.checkout_shell
      if (prev.checkout_skin) next.checkout_skin = prev.checkout_skin
      if (prev.checkout_background_contexts) {
        next.checkout_background_contexts = prev.checkout_background_contexts
      }
      return next
    })
  }

  const clearPreset = () => {
    onChange((prev) => {
      const next = { ...prev }
      delete next.preset
      return next
    })
  }

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold text-foreground">
            Starter Presets
          </h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Pick a curated look in one click, then refine any color, font, or
            surface.
          </p>
        </div>
        {draft.preset && scope.parentLabel && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 shrink-0 gap-1 px-2 text-xs text-muted-foreground"
            onClick={clearPreset}
          >
            <RotateCcw className="h-3 w-3" />
            Inherit
          </Button>
        )}
      </div>

      {scope.parentLabel && !draft.preset && effective.preset && (
        <div className="flex items-center gap-1.5 rounded-md border bg-muted/40 px-2.5 py-1.5 text-[11px] text-muted-foreground">
          <Layers className="h-3.5 w-3.5 shrink-0" />
          <span>
            Inheriting preset from{" "}
            <strong className="font-medium text-foreground">
              {scope.parentLabel}
            </strong>
            . Click any preset below to override for this scope.
          </span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-2.5 @[340px]:grid-cols-2">
        {THEME_PRESETS.map((preset) => {
          const isSelected = activePresetId === preset.id
          const [bg, primary, accent] = preset.previewSwatches
          const isDark = preset.config.colors?.mode === "dark"
          const surface =
            preset.config.colors?.surface_color ??
            (isDark ? "#18181b" : "#ffffff")
          const border =
            preset.config.colors?.border_color ??
            (isDark ? "rgba(255,255,255,0.14)" : "rgba(0,0,0,0.1)")
          const radius = preset.config.shape?.border_radius ?? "0.5rem"

          return (
            <button
              key={preset.id}
              type="button"
              onClick={() => applyPreset(preset)}
              aria-pressed={isSelected}
              data-preset-id={preset.id}
              className={cn(
                "group relative flex min-w-0 flex-col overflow-hidden rounded-lg border text-left transition-all hover:border-foreground/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                isSelected
                  ? "border-primary ring-2 ring-primary/30"
                  : "border-border bg-card",
              )}
            >
              {/* Miniature visual preview */}
              <div
                className="relative h-20 w-full overflow-hidden p-2.5"
                style={{ backgroundColor: bg }}
              >
                <div
                  className="flex h-full flex-col justify-between p-2"
                  style={{
                    backgroundColor: surface,
                    border: `1px solid ${border}`,
                    borderRadius: radius,
                    boxShadow:
                      preset.config.shape?.card_style === "brutalist"
                        ? `2px 2px 0 0 ${primary}`
                        : preset.config.shape?.card_style === "elevated"
                          ? "0 4px 12px rgba(0,0,0,0.08)"
                          : undefined,
                  }}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <div
                      className="h-2 w-12 rounded-full opacity-80"
                      style={{
                        backgroundColor:
                          preset.config.colors?.foreground_color ?? primary,
                      }}
                    />
                    <span
                      className="h-2.5 w-6 rounded-full"
                      style={{ backgroundColor: accent }}
                    />
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span
                      className="h-3.5 w-10"
                      style={{
                        backgroundColor: primary,
                        borderRadius: preset.config.shape?.radius ?? "0.375rem",
                      }}
                    />
                    <span
                      className="h-2 w-8 rounded-full opacity-35"
                      style={{
                        backgroundColor:
                          preset.config.colors?.foreground_color ?? primary,
                      }}
                    />
                  </div>
                </div>

                {isSelected && (
                  <span className="absolute right-2 top-2 flex h-5 w-5 items-center justify-center rounded-full bg-primary text-primary-foreground shadow-xs">
                    <Check className="h-3 w-3" />
                  </span>
                )}
              </div>

              {/* Metadata + Swatches */}
              <div className="flex min-w-0 flex-1 flex-col gap-1.5 p-2.5">
                <div className="flex min-w-0 flex-wrap items-center justify-between gap-1.5">
                  <span className="text-xs font-semibold text-foreground">
                    {preset.name}
                  </span>
                  <Badge
                    variant="secondary"
                    className="min-h-4 shrink-0 whitespace-nowrap px-1.5 text-[10px] font-normal leading-none"
                  >
                    {CATEGORY_LABELS[preset.category]}
                  </Badge>
                </div>
                <p className="text-[11px] leading-snug text-muted-foreground">
                  {preset.tagline}
                </p>
                <div className="mt-auto flex min-w-0 flex-wrap items-center gap-1 pt-1">
                  {preset.previewSwatches.map((swatch, idx) => (
                    <span
                      key={idx}
                      className="h-3.5 w-3.5 rounded-full border border-black/15"
                      style={{ backgroundColor: swatch }}
                      title={swatch}
                    />
                  ))}
                  {preset.config.typography?.font_heading_family && (
                    <span className="ml-auto text-[10px] text-muted-foreground">
                      {preset.config.typography.font_heading_family}
                    </span>
                  )}
                </div>
              </div>
            </button>
          )
        })}
      </div>
    </div>
  )
}
