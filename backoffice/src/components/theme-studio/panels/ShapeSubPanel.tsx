import type { BadgeStyle, ButtonStyle, CardStyle } from "@edgeos/shared-theme"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { cn } from "@/lib/utils"
import {
  applyRadiusPreset,
  hasSectionOverride,
  normalizeRadiusPx,
  resetSectionInLayer,
  SHAPE_RADIUS_PRESETS,
} from "../themeHelpers"
import type { StudioInspectorContext } from "../types"
import { SectionHeader } from "./SectionHeader"

const CARD_RADIUS_PRESETS = [
  { id: "sharp", label: "Sharp", value: "0px" },
  { id: "subtle", label: "Subtle", value: "6px" },
  { id: "rounded", label: "Rounded", value: "12px" },
  { id: "soft", label: "Soft", value: "20px" },
  { id: "pill", label: "Pill", value: "24px" },
] as const

const CARD_STYLES: { value: CardStyle; label: string; hint: string }[] = [
  { value: "flat", label: "Flat", hint: "Borderless fill" },
  { value: "bordered", label: "Bordered", hint: "Crisp hairline" },
  { value: "elevated", label: "Elevated", hint: "Layered shadow" },
  { value: "glass", label: "Glass", hint: "Frosted backdrop" },
  { value: "brutalist", label: "Brutalist", hint: "Hard ink offset" },
]

const BUTTON_STYLES: { value: ButtonStyle; label: string; hint: string }[] = [
  { value: "solid", label: "Solid", hint: "Filled primary" },
  { value: "soft", label: "Soft", hint: "Tinted wash" },
  { value: "outline", label: "Outline", hint: "Bordered stroke" },
  { value: "gradient", label: "Gradient", hint: "Brand shimmer" },
]

const BADGE_STYLES: { value: BadgeStyle; label: string; hint: string }[] = [
  { value: "pill", label: "Pill", hint: "Full capsule" },
  { value: "rounded", label: "Rounded", hint: "Soft corners" },
  { value: "square", label: "Square", hint: "Crisp edges" },
  { value: "outline", label: "Outline", hint: "Hairline stroke" },
]

export function ShapeSubPanel({
  draft,
  effective,
  onChange,
}: StudioInspectorContext) {
  const currentRadius = normalizeRadiusPx(
    effective.shape?.radius ?? effective.radius ?? "8px",
  )
  const currentCardRadius = normalizeRadiusPx(
    effective.shape?.border_radius ?? effective.border_radius ?? "12px",
  )
  const currentCardStyle: CardStyle = effective.shape?.card_style ?? "bordered"
  const currentButtonStyle: ButtonStyle =
    effective.shape?.button_style ?? "solid"
  const currentBadgeStyle: BadgeStyle = effective.shape?.badge_style ?? "pill"
  const primary = effective.colors?.primary_color ?? "#18181b"
  const accent = effective.colors?.accent_color ?? "#6366f1"

  return (
    <div className="space-y-4">
      <SectionHeader
        title="Shape & Surfaces"
        description="Dial in corner radii, card elevation, button, and badge treatment."
        hasOverride={hasSectionOverride(draft, "shape")}
        onReset={() => onChange((prev) => resetSectionInLayer(prev, "shape"))}
      />

      {/* Control Radius */}
      <div className="space-y-2">
        <Label className="text-xs font-medium">Control Radius</Label>
        <div className="grid grid-cols-5 gap-1.5">
          {SHAPE_RADIUS_PRESETS.map((preset) => {
            const active = currentRadius === preset.radius
            return (
              <button
                key={preset.id}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  onChange((prev) => applyRadiusPreset(prev, preset))
                }
                className={cn(
                  "flex min-w-0 flex-col items-center gap-1 overflow-hidden rounded-md border px-1 py-2 text-center transition-all",
                  active
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <span
                  className="h-5 w-5 shrink-0 border-2 border-foreground/70 bg-muted"
                  style={{ borderRadius: preset.radius }}
                />
                <span className="w-full text-[10px] font-medium leading-none">
                  {preset.label}
                </span>
                <span className="w-full truncate font-mono text-[9px] text-muted-foreground">
                  {preset.pxLabel}
                </span>
              </button>
            )
          })}
        </div>
      </div>

      {/* Card Radius */}
      <div className="space-y-2">
        <Label className="text-xs font-medium">Card Radius</Label>
        <div className="grid grid-cols-5 gap-1.5">
          {CARD_RADIUS_PRESETS.map((preset) => {
            const active = currentCardRadius === preset.value
            return (
              <button
                key={preset.id}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  onChange((prev) => {
                    const next = {
                      ...prev,
                      shape: {
                        ...(prev.shape ?? {}),
                        border_radius: preset.value,
                      },
                    }
                    delete next.border_radius
                    return next
                  })
                }
                className={cn(
                  "flex min-w-0 flex-col items-center gap-1 overflow-hidden rounded-md border px-1 py-2 text-center transition-all",
                  active
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <span
                  className="h-5 w-7 shrink-0 border-2 border-foreground/70 bg-muted"
                  style={{ borderRadius: preset.value }}
                />
                <span className="w-full text-[10px] font-medium leading-none">
                  {preset.label}
                </span>
                <span className="w-full truncate font-mono text-[9px] text-muted-foreground">
                  {preset.value}
                </span>
              </button>
            )
          })}
        </div>
      </div>

      <Separator />

      {/* Card Style */}
      <div className="space-y-2">
        <Label className="text-xs font-medium">Card Style</Label>
        <div className="grid grid-cols-2 gap-2 @[380px]:grid-cols-3">
          {CARD_STYLES.map((option) => {
            const active = currentCardStyle === option.value
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  onChange((prev) => ({
                    ...prev,
                    shape: {
                      ...(prev.shape ?? {}),
                      card_style: option.value,
                    },
                  }))
                }
                className={cn(
                  "flex min-w-0 flex-col gap-1.5 overflow-hidden rounded-lg border p-2 text-left transition-all",
                  active
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <div
                  className={cn(
                    "h-7 w-full rounded bg-background",
                    option.value === "flat" && "bg-muted/70",
                    option.value === "bordered" && "border border-border",
                    option.value === "elevated" &&
                      "border border-border/40 shadow-md",
                    option.value === "glass" &&
                      "border border-foreground/15 bg-background/60 backdrop-blur",
                    option.value === "brutalist" &&
                      "rounded-none border-2 border-foreground shadow-[2px_2px_0_0_currentColor]",
                  )}
                />
                <div className="min-w-0">
                  <div className="truncate text-[11px] font-medium leading-tight">
                    {option.label}
                  </div>
                  <div className="text-[10px] text-muted-foreground">
                    {option.hint}
                  </div>
                </div>
              </button>
            )
          })}
        </div>
      </div>

      <Separator />

      {/* Button Style */}
      <div className="space-y-2">
        <Label className="text-xs font-medium">Button Style</Label>
        <div className="grid grid-cols-2 gap-2">
          {BUTTON_STYLES.map((option) => {
            const active = currentButtonStyle === option.value
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  onChange((prev) => ({
                    ...prev,
                    shape: {
                      ...(prev.shape ?? {}),
                      button_style: option.value,
                    },
                  }))
                }
                className={cn(
                  "flex min-w-0 flex-col gap-2 overflow-hidden rounded-lg border p-2.5 text-left transition-all",
                  active
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <div
                  className="flex h-6 items-center justify-center text-[10px] font-semibold"
                  style={{
                    borderRadius: currentRadius || "6px",
                    ...(option.value === "solid"
                      ? { backgroundColor: primary, color: "#ffffff" }
                      : option.value === "soft"
                        ? {
                            backgroundColor: `color-mix(in oklab, ${primary} 15%, transparent)`,
                            color: primary,
                          }
                        : option.value === "outline"
                          ? {
                              border: `1.5px solid ${primary}`,
                              color: primary,
                            }
                          : {
                              backgroundImage: `linear-gradient(135deg, ${primary}, ${accent})`,
                              color: "#ffffff",
                            }),
                  }}
                >
                  Continue
                </div>
                <div className="min-w-0">
                  <div className="truncate text-[11px] font-medium leading-tight">
                    {option.label}
                  </div>
                  <div className="text-[10px] text-muted-foreground">
                    {option.hint}
                  </div>
                </div>
              </button>
            )
          })}
        </div>
      </div>

      <Separator />

      {/* Badge & Pill Style */}
      <div className="space-y-2">
        <Label className="text-xs font-medium">Badge &amp; Pill Style</Label>
        <div className="grid grid-cols-2 gap-2">
          {BADGE_STYLES.map((option) => {
            const active = currentBadgeStyle === option.value
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  onChange((prev) => ({
                    ...prev,
                    shape: {
                      ...(prev.shape ?? {}),
                      badge_style: option.value,
                    },
                  }))
                }
                className={cn(
                  "flex min-w-0 flex-col gap-2 overflow-hidden rounded-lg border p-2.5 text-left transition-all",
                  active
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <div className="flex h-6 items-center">
                  <span
                    className="inline-flex items-center px-2 py-0.5 text-[10px] font-semibold leading-none"
                    style={
                      option.value === "pill"
                        ? {
                            borderRadius: "9999px",
                            backgroundColor: `color-mix(in oklab, ${primary} 15%, transparent)`,
                            color: primary,
                          }
                        : option.value === "rounded"
                          ? {
                              borderRadius: "6px",
                              backgroundColor: `color-mix(in oklab, ${primary} 15%, transparent)`,
                              color: primary,
                            }
                          : option.value === "square"
                            ? {
                                borderRadius: "0px",
                                backgroundColor: `color-mix(in oklab, ${primary} 15%, transparent)`,
                                color: primary,
                              }
                            : {
                                borderRadius: "9999px",
                                backgroundColor: "transparent",
                                border: `1.5px solid ${primary}`,
                                color: primary,
                              }
                    }
                  >
                    Confirmed
                  </span>
                </div>
                <div className="min-w-0">
                  <div className="truncate text-[11px] font-medium leading-tight">
                    {option.label}
                  </div>
                  <div className="text-[10px] text-muted-foreground">
                    {option.hint}
                  </div>
                </div>
              </button>
            )
          })}
        </div>
      </div>
    </div>
  )
}
