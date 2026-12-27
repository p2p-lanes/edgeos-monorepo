import type {
  HeadingTracking,
  HeadingWeight,
  ThemeTypography,
} from "@edgeos/shared-theme"
import { GoogleFontPicker } from "@/components/forms/GoogleFontPicker"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { Switch } from "@/components/ui/switch"
import { cn } from "@/lib/utils"
import {
  applyFontPairing,
  CURATED_FONT_PAIRINGS,
  hasSectionOverride,
  resetSectionInLayer,
} from "../themeHelpers"
import type { StudioInspectorContext } from "../types"
import { SectionHeader } from "./SectionHeader"

const BASE_SIZES = ["14px", "15px", "16px", "18px"] as const
const HEADING_SCALES = [1.25, 1.5, 1.75, 2.0] as const
const HEADING_WEIGHTS: readonly HeadingWeight[] = [500, 600, 700, 800]
const TRACKING_OPTIONS: { value: HeadingTracking; label: string }[] = [
  { value: "tight", label: "Tight" },
  { value: "normal", label: "Normal" },
  { value: "wide", label: "Wide" },
]

export function TypographySubPanel({
  draft,
  effective,
  onChange,
}: StudioInspectorContext) {
  const setTypography = <K extends keyof ThemeTypography>(
    key: K,
    value: ThemeTypography[K] | undefined,
  ) => {
    onChange((prev) => {
      const typography = { ...(prev.typography ?? {}) }
      if (value === undefined || value === "") {
        delete typography[key]
      } else {
        typography[key] = value
      }
      return { ...prev, typography }
    })
  }

  const currentBaseSize = effective.typography?.font_base_size ?? "16px"
  const currentScale = effective.typography?.font_heading_scale ?? 1.5
  const currentWeight = effective.typography?.heading_weight ?? 600
  const currentTracking = effective.typography?.heading_tracking ?? "tight"

  return (
    <div className="space-y-4">
      <SectionHeader
        title="Typography"
        description="Choose Google Fonts, scale, weight, and eyebrow styling."
        hasOverride={hasSectionOverride(draft, "typography")}
        onReset={() =>
          onChange((prev) => resetSectionInLayer(prev, "typography"))
        }
      />

      {/* Curated Pairings */}
      <div className="space-y-2">
        <Label className="text-xs font-medium">Curated Pairings</Label>
        <div className="grid grid-cols-2 gap-1.5">
          {CURATED_FONT_PAIRINGS.map((pairing) => {
            const active =
              effective.typography?.font_heading_family === pairing.heading &&
              effective.typography?.font_family === pairing.body
            return (
              <button
                key={pairing.id}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  onChange((prev) => applyFontPairing(prev, pairing))
                }
                className={cn(
                  "min-w-0 overflow-hidden rounded-md border px-2 py-1.5 text-left transition-colors",
                  active
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <div className="truncate text-[11px] font-semibold">
                  {pairing.name}
                </div>
                <div className="text-[10px] text-muted-foreground">
                  {pairing.heading}
                  {pairing.heading !== pairing.body ? ` / ${pairing.body}` : ""}
                </div>
              </button>
            )
          })}
        </div>
      </div>

      <Separator />

      {/* Google Font Pickers */}
      <div className="space-y-3">
        <div className="space-y-1.5">
          <div>
            <Label className="text-xs font-medium">Heading Font</Label>
            <p className="text-[11px] leading-snug text-muted-foreground">
              Titles & section headers
            </p>
          </div>
          <GoogleFontPicker
            className="w-full"
            value={draft.typography?.font_heading_family ?? ""}
            placeholder={
              effective.typography?.font_heading_family ?? "Portal default"
            }
            onChange={(family) =>
              setTypography("font_heading_family", family || undefined)
            }
            aria-label="Heading font"
          />
        </div>

        <div className="space-y-1.5">
          <div>
            <Label className="text-xs font-medium">Body Font</Label>
            <p className="text-[11px] leading-snug text-muted-foreground">
              UI copy, labels & paragraphs
            </p>
          </div>
          <GoogleFontPicker
            className="w-full"
            value={draft.typography?.font_family ?? ""}
            placeholder={effective.typography?.font_family ?? "Portal default"}
            onChange={(family) =>
              setTypography("font_family", family || undefined)
            }
            aria-label="Body font"
          />
        </div>

        <div className="space-y-1.5">
          <div>
            <Label className="text-xs font-medium">Mono Font</Label>
            <p className="text-[11px] leading-snug text-muted-foreground">
              Codes, prices & technical pills
            </p>
          </div>
          <GoogleFontPicker
            className="w-full"
            value={draft.typography?.font_mono_family ?? ""}
            placeholder={
              effective.typography?.font_mono_family ?? "System monospace"
            }
            onChange={(family) =>
              setTypography("font_mono_family", family || undefined)
            }
            aria-label="Mono font"
          />
        </div>
      </div>

      <Separator />

      {/* Segmented Visual Controls */}
      <div className="space-y-3">
        <div className="space-y-1.5">
          <Label className="text-xs font-medium">Base Size</Label>
          <div className="grid grid-cols-4 gap-1 rounded-md border bg-muted/30 p-0.5">
            {BASE_SIZES.map((size) => (
              <button
                key={size}
                type="button"
                aria-pressed={currentBaseSize === size}
                onClick={() => setTypography("font_base_size", size)}
                className={cn(
                  "h-7 min-w-0 truncate rounded-sm px-1 font-mono text-xs font-medium transition-colors",
                  currentBaseSize === size
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {size}
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-1.5">
          <Label className="text-xs font-medium">Heading Scale</Label>
          <div className="grid grid-cols-4 gap-1 rounded-md border bg-muted/30 p-0.5">
            {HEADING_SCALES.map((scale) => (
              <button
                key={scale}
                type="button"
                aria-pressed={Math.abs(currentScale - scale) < 0.06}
                onClick={() => setTypography("font_heading_scale", scale)}
                className={cn(
                  "h-7 min-w-0 truncate rounded-sm px-1 font-mono text-xs font-medium transition-colors",
                  Math.abs(currentScale - scale) < 0.06
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {scale}×
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-1.5">
          <Label className="text-xs font-medium">Heading Weight</Label>
          <div className="grid grid-cols-4 gap-1 rounded-md border bg-muted/30 p-0.5">
            {HEADING_WEIGHTS.map((weight) => (
              <button
                key={weight}
                type="button"
                aria-pressed={currentWeight === weight}
                onClick={() => setTypography("heading_weight", weight)}
                className={cn(
                  "h-7 min-w-0 truncate rounded-sm px-1 font-mono text-xs transition-colors",
                  currentWeight === weight
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
                style={{ fontWeight: weight }}
              >
                {weight}
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-1.5">
          <Label className="text-xs font-medium">Heading Tracking</Label>
          <div className="grid grid-cols-3 gap-1 rounded-md border bg-muted/30 p-0.5">
            {TRACKING_OPTIONS.map((option) => (
              <button
                key={option.value}
                type="button"
                aria-pressed={currentTracking === option.value}
                onClick={() => setTypography("heading_tracking", option.value)}
                className={cn(
                  "h-7 min-w-0 truncate rounded-sm px-1 text-xs font-medium transition-colors",
                  currentTracking === option.value
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center justify-between gap-2 pt-1">
          <div className="min-w-0 flex-1">
            <Label htmlFor="uppercase-eyebrows" className="text-xs font-medium">
              Uppercase Eyebrows
            </Label>
            <p className="text-[11px] leading-snug text-muted-foreground">
              Style kicker labels in tracked uppercase
            </p>
          </div>
          <Switch
            id="uppercase-eyebrows"
            className="shrink-0"
            checked={Boolean(effective.typography?.uppercase_eyebrows)}
            onCheckedChange={(checked) =>
              setTypography("uppercase_eyebrows", checked)
            }
          />
        </div>
      </div>
    </div>
  )
}
