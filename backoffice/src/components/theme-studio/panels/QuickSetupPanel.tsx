import {
  type CardStyle,
  contrastRatio,
  meetsWcagAA,
  pickReadableForeground,
  type ThemeColors,
  type ThemeMode,
} from "@edgeos/shared-theme"
import { Moon, Sun } from "lucide-react"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { cn } from "@/lib/utils"
import { ContrastBadge, StudioColorField } from "../StudioColorField"
import {
  applyFontPairing,
  applyRadiusPreset,
  CURATED_FONT_PAIRINGS,
  normalizeRadiusPx,
  SHAPE_RADIUS_PRESETS,
  setColorIn,
} from "../themeHelpers"
import type { StudioInspectorContext } from "../types"
import type { ThemeHistorySetOptions } from "../useThemeHistory"

const CARD_STYLE_OPTIONS: {
  value: CardStyle
  label: string
  hint: string
}[] = [
  { value: "flat", label: "Flat", hint: "Clean fill" },
  { value: "bordered", label: "Bordered", hint: "Crisp hairline" },
  { value: "elevated", label: "Elevated", hint: "Soft shadow" },
  { value: "glass", label: "Frosted Glass", hint: "Translucent blur" },
  { value: "brutalist", label: "Brutalist", hint: "Offset ink edge" },
]

export function QuickSetupPanel({
  draft,
  effective,
  onChange,
}: StudioInspectorContext) {
  const mode: ThemeMode = effective.colors?.mode === "dark" ? "dark" : "light"
  const primaryColor = effective.colors?.primary_color ?? "#18181b"
  const primaryFg =
    effective.colors?.primary_foreground_color ??
    pickReadableForeground(primaryColor)
  const accentColor = effective.colors?.accent_color ?? "#e4e4e7"
  const tintIntensity = effective.colors?.surface_tint_intensity ?? 0
  const currentRadiusPx = normalizeRadiusPx(
    effective.shape?.radius ?? effective.radius ?? "8px",
  )
  const currentCardStyle: CardStyle = effective.shape?.card_style ?? "bordered"

  const buttonRatio = contrastRatio(primaryFg, primaryColor)
  const buttonPassesAA = meetsWcagAA(primaryFg, primaryColor)

  const setColor = <K extends keyof ThemeColors>(
    key: K,
    value: ThemeColors[K] | undefined,
    options?: ThemeHistorySetOptions,
  ) => {
    onChange((prev) => setColorIn(prev, key, value), options)
  }

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-sm font-semibold text-foreground">Quick Setup</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">
          Adjust mode, brand colors, typography, and feel in seconds.
        </p>
      </div>

      {/* Mode tiles */}
      <div className="space-y-2">
        <Label className="text-xs font-medium">Appearance Mode</Label>
        <div className="grid grid-cols-2 gap-2">
          {(
            [
              {
                id: "light",
                label: "Light",
                icon: Sun,
                bg: "#ffffff",
                bar: "#f4f4f5",
                ink: "#18181b",
              },
              {
                id: "dark",
                label: "Dark",
                icon: Moon,
                bg: "#09090f",
                bar: "#181824",
                ink: "#f8fafc",
              },
            ] as const
          ).map((option) => {
            const Icon = option.icon
            const active = mode === option.id
            return (
              <button
                key={option.id}
                type="button"
                aria-pressed={active}
                onClick={() => setColor("mode", option.id)}
                className={cn(
                  "flex min-w-0 flex-col items-center gap-2 overflow-hidden rounded-lg border p-2.5 text-center transition-all",
                  active
                    ? "border-primary bg-primary/5 ring-2 ring-primary/25"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <div
                  className="flex h-9 w-14 shrink-0 flex-col justify-between rounded border p-1"
                  style={{ backgroundColor: option.bg }}
                >
                  <div
                    className="h-1.5 w-6 rounded-full"
                    style={{ backgroundColor: option.ink }}
                  />
                  <div
                    className="h-2.5 w-full rounded-xs"
                    style={{ backgroundColor: option.bar }}
                  />
                </div>
                <div className="flex min-w-0 max-w-full items-center justify-center gap-1.5">
                  <Icon className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  <span className="truncate text-xs font-medium">
                    {option.label}
                  </span>
                </div>
              </button>
            )
          })}
        </div>
      </div>

      <Separator />

      {/* Brand Colors + WCAG Contrast */}
      <div className="space-y-3">
        <Label className="text-xs font-medium">Brand Palette</Label>
        <StudioColorField
          label="Primary"
          description="Buttons, active links & highlights"
          value={draft.colors?.primary_color}
          fallback={primaryColor}
          onChange={(val, opts) => setColor("primary_color", val, opts)}
          onReset={() => setColor("primary_color", undefined)}
        />
        {buttonRatio !== null && buttonPassesAA !== null && (
          <ContrastBadge
            ratio={buttonRatio}
            passesAA={buttonPassesAA}
            label="Button text vs Primary"
            onAutoFix={
              !buttonPassesAA
                ? () =>
                    setColor(
                      "primary_foreground_color",
                      pickReadableForeground(primaryColor),
                    )
                : undefined
            }
          />
        )}

        <StudioColorField
          label="Accent"
          description="Badges, secondary emphasis & ambient gradients"
          value={draft.colors?.accent_color}
          fallback={accentColor}
          onChange={(val, opts) => setColor("accent_color", val, opts)}
          onReset={() => setColor("accent_color", undefined)}
        />

        {/* Surface Tint Intensity */}
        <div className="space-y-1.5 pt-1">
          <div className="flex items-center justify-between gap-2 text-xs">
            <Label
              htmlFor="quick-surface-tint"
              className="min-w-0 truncate text-xs font-medium"
            >
              Surface Tint Intensity
            </Label>
            <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
              {Math.round(tintIntensity)}%
            </span>
          </div>
          <input
            id="quick-surface-tint"
            type="range"
            min={0}
            max={100}
            step={2}
            value={tintIntensity}
            onChange={(e) =>
              setColor("surface_tint_intensity", Number(e.target.value), {
                mergeKey: "slider:surface_tint_intensity",
              })
            }
            className="h-1.5 w-full cursor-pointer accent-primary"
          />
          <p className="text-[11px] text-muted-foreground">
            Softly infuses neutral canvases with your primary brand hue.
          </p>
        </div>
      </div>

      <Separator />

      {/* Curated Typography Pairings */}
      <div className="space-y-2">
        <Label className="text-xs font-medium">Typography Pairings</Label>
        <div className="grid grid-cols-2 gap-2">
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
                  "flex min-w-0 flex-col overflow-hidden rounded-lg border p-2.5 text-left transition-all",
                  active
                    ? "border-primary bg-primary/5 ring-2 ring-primary/25"
                    : "border-border hover:border-foreground/30",
                )}
              >
                <span className="truncate text-xs font-semibold text-foreground">
                  {pairing.name}
                </span>
                <span className="text-[11px] text-muted-foreground">
                  {pairing.heading}
                  {pairing.heading !== pairing.body ? ` + ${pairing.body}` : ""}
                </span>
                <span className="mt-1 text-[10px] text-muted-foreground/80">
                  {pairing.vibe}
                </span>
              </button>
            )
          })}
        </div>
      </div>

      <Separator />

      {/* Visual Shape Strip */}
      <div className="space-y-2">
        <Label className="text-xs font-medium">Corner Roundness</Label>
        <div className="grid grid-cols-5 gap-1.5">
          {SHAPE_RADIUS_PRESETS.map((preset) => {
            const active = currentRadiusPx === preset.radius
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

      <Separator />

      {/* Card Style Tiles */}
      <div className="space-y-2">
        <Label className="text-xs font-medium">Card Style</Label>
        <div className="grid grid-cols-2 gap-2 @[380px]:grid-cols-3">
          {CARD_STYLE_OPTIONS.map((option) => {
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
    </div>
  )
}
