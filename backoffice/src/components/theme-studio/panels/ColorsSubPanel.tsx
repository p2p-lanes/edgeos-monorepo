import {
  pickReadableForeground,
  type ThemeColors,
  type ThemeMode,
} from "@edgeos/shared-theme"
import { ChevronDown, Moon, Sun } from "lucide-react"
import { useState } from "react"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { Switch } from "@/components/ui/switch"
import { cn } from "@/lib/utils"
import { StudioColorField } from "../StudioColorField"
import {
  hasSectionOverride,
  resetSectionInLayer,
  setColorIn,
} from "../themeHelpers"
import type { StudioInspectorContext } from "../types"
import type { ThemeHistorySetOptions } from "../useThemeHistory"
import { SectionHeader } from "./SectionHeader"

export function ColorsSubPanel({
  draft,
  effective,
  onChange,
}: StudioInspectorContext) {
  const [checkoutOpen, setCheckoutOpen] = useState(false)
  const mode: ThemeMode = effective.colors?.mode === "dark" ? "dark" : "light"
  const isDark = mode === "dark"

  const primaryColor = effective.colors?.primary_color ?? "#18181b"
  const autoPrimaryFg = pickReadableForeground(primaryColor)
  const isCustomPrimaryFg = Boolean(draft.colors?.primary_foreground_color)
  const effectivePrimaryFg =
    effective.colors?.primary_foreground_color ?? autoPrimaryFg

  const effectiveBg =
    effective.colors?.background_color ?? (isDark ? "#09090f" : "#ffffff")
  const effectiveFg =
    effective.colors?.foreground_color ??
    pickReadableForeground(effectiveBg, "#f8fafc", "#0f172a")
  const tintIntensity = effective.colors?.surface_tint_intensity ?? 0
  const watermarkVisible = effective.checkout_watermark_visible !== false

  const setColor = <K extends keyof ThemeColors>(
    key: K,
    value: ThemeColors[K] | undefined,
    options?: ThemeHistorySetOptions,
  ) => {
    onChange((prev) => setColorIn(prev, key, value), options)
  }

  return (
    <div className="space-y-4">
      <SectionHeader
        title="Colors & Surfaces"
        description="Fine-tune brand palette, canvas surfaces, and checkout chrome."
        hasOverride={hasSectionOverride(draft, "colors")}
        onReset={() => onChange((prev) => resetSectionInLayer(prev, "colors"))}
      />

      {/* Mode segmented control */}
      <div className="flex items-center justify-between gap-2">
        <Label className="min-w-0 text-xs font-medium">Mode</Label>
        <div className="inline-flex shrink-0 rounded-md border bg-muted/40 p-0.5">
          {(
            [
              { id: "light", label: "Light", icon: Sun },
              { id: "dark", label: "Dark", icon: Moon },
            ] as const
          ).map((item) => {
            const Icon = item.icon
            const active = mode === item.id
            return (
              <button
                key={item.id}
                type="button"
                aria-pressed={active}
                onClick={() => setColor("mode", item.id)}
                className={cn(
                  "inline-flex h-7 items-center gap-1.5 whitespace-nowrap rounded-sm px-2.5 text-xs font-medium transition-colors",
                  active
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                {item.label}
              </button>
            )
          })}
        </div>
      </div>

      <Separator />

      {/* Brand Palette */}
      <div className="space-y-3">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
          Brand
        </p>
        <StudioColorField
          label="Primary"
          value={draft.colors?.primary_color}
          fallback={primaryColor}
          onChange={(v, opts) => setColor("primary_color", v, opts)}
          onReset={() => setColor("primary_color", undefined)}
        />

        {/* Primary Text Auto/Custom */}
        <div className="space-y-2 rounded-md border bg-muted/20 p-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="min-w-0 flex-1">
              <Label className="text-xs font-medium">Primary Text</Label>
              <p className="text-[11px] leading-snug text-muted-foreground">
                {isCustomPrimaryFg
                  ? "Custom foreground"
                  : "Auto-computed for readability"}
              </p>
            </div>
            <div className="inline-flex shrink-0 rounded-md border bg-muted/40 p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setColor("primary_foreground_color", undefined)}
                className={cn(
                  "whitespace-nowrap rounded-sm px-2 py-0.5 font-medium transition-colors",
                  !isCustomPrimaryFg
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground",
                )}
              >
                Auto
              </button>
              <button
                type="button"
                onClick={() =>
                  setColor(
                    "primary_foreground_color",
                    effectivePrimaryFg || autoPrimaryFg,
                  )
                }
                className={cn(
                  "whitespace-nowrap rounded-sm px-2 py-0.5 font-medium transition-colors",
                  isCustomPrimaryFg
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground",
                )}
              >
                Custom
              </button>
            </div>
          </div>

          {isCustomPrimaryFg && (
            <StudioColorField
              label="Text Color"
              value={draft.colors?.primary_foreground_color}
              fallback={autoPrimaryFg}
              onChange={(v, opts) =>
                setColor("primary_foreground_color", v, opts)
              }
              onReset={() => setColor("primary_foreground_color", undefined)}
              contrastAgainst={{
                color: primaryColor,
                label: "on Primary",
                onAutoFix: (fixed) =>
                  setColor("primary_foreground_color", fixed),
              }}
            />
          )}
        </div>

        <StudioColorField
          label="Secondary"
          value={draft.colors?.secondary_color}
          fallback={
            effective.colors?.secondary_color ??
            (isDark ? "#27272a" : "#f4f4f5")
          }
          onChange={(v, opts) => setColor("secondary_color", v, opts)}
          onReset={() => setColor("secondary_color", undefined)}
        />

        <StudioColorField
          label="Accent"
          value={draft.colors?.accent_color}
          fallback={
            effective.colors?.accent_color ?? (isDark ? "#38bdf8" : "#e4e4e7")
          }
          onChange={(v, opts) => setColor("accent_color", v, opts)}
          onReset={() => setColor("accent_color", undefined)}
        />
      </div>

      <Separator />

      {/* Core Surfaces */}
      <div className="space-y-3">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
          Canvas & Chrome
        </p>

        <StudioColorField
          label="Page Background"
          value={draft.colors?.background_color}
          fallback={effectiveBg}
          onChange={(v, opts) => setColor("background_color", v, opts)}
          onReset={() => setColor("background_color", undefined)}
        />

        <StudioColorField
          label="Foreground Text"
          value={draft.colors?.foreground_color}
          fallback={effectiveFg}
          onChange={(v, opts) => setColor("foreground_color", v, opts)}
          onReset={() => setColor("foreground_color", undefined)}
          contrastAgainst={{
            color: effectiveBg,
            label: "on Background",
            onAutoFix: (fixed) => setColor("foreground_color", fixed),
          }}
        />

        <StudioColorField
          label="Card Surface"
          value={draft.colors?.surface_color}
          fallback={
            effective.colors?.surface_color ?? (isDark ? "#18181b" : "#ffffff")
          }
          onChange={(v, opts) => setColor("surface_color", v, opts)}
          onReset={() => setColor("surface_color", undefined)}
        />

        <StudioColorField
          label="Sidebar Background"
          value={draft.colors?.sidebar_background_color}
          fallback={
            effective.colors?.sidebar_background_color ??
            (isDark ? "#111118" : "#fafafa")
          }
          onChange={(v, opts) => setColor("sidebar_background_color", v, opts)}
          onReset={() => setColor("sidebar_background_color", undefined)}
        />

        <StudioColorField
          label="Sidebar Text"
          value={draft.colors?.sidebar_foreground_color}
          fallback={
            effective.colors?.sidebar_foreground_color ??
            (isDark ? "#e4e4e7" : "#27272a")
          }
          onChange={(v, opts) => setColor("sidebar_foreground_color", v, opts)}
          onReset={() => setColor("sidebar_foreground_color", undefined)}
        />

        <StudioColorField
          label="Border"
          value={draft.colors?.border_color}
          fallback={
            effective.colors?.border_color ?? (isDark ? "#27272a" : "#e4e4e7")
          }
          onChange={(v, opts) => setColor("border_color", v, opts)}
          onReset={() => setColor("border_color", undefined)}
        />

        <div className="space-y-1.5 pt-1">
          <div className="flex items-center justify-between text-xs">
            <Label
              htmlFor="colors-surface-tint"
              className="text-xs font-medium"
            >
              Surface Tint
            </Label>
            <span className="font-mono text-[11px] text-muted-foreground">
              {Math.round(tintIntensity)}%
            </span>
          </div>
          <input
            id="colors-surface-tint"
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
        </div>
      </div>

      <Separator />

      {/* Collapsible Checkout Surfaces */}
      <Collapsible open={checkoutOpen} onOpenChange={setCheckoutOpen}>
        <CollapsibleTrigger asChild>
          <button
            type="button"
            className="flex w-full min-w-0 items-center justify-between gap-2 rounded-md border bg-muted/30 px-3 py-2 text-left text-xs font-medium hover:bg-muted/50"
          >
            <span className="truncate">Checkout Surfaces</span>
            <ChevronDown
              className={cn(
                "h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform",
                checkoutOpen && "rotate-180",
              )}
            />
          </button>
        </CollapsibleTrigger>
        <CollapsibleContent className="space-y-3 pt-3">
          <StudioColorField
            label="Navbar Background"
            value={draft.colors?.checkout_navbar_bg}
            fallback={effective.colors?.checkout_navbar_bg ?? effectiveBg}
            onChange={(v, opts) => setColor("checkout_navbar_bg", v, opts)}
            onReset={() => setColor("checkout_navbar_bg", undefined)}
          />
          <StudioColorField
            label="Navbar Text"
            value={draft.colors?.checkout_nav_text_color}
            fallback={
              effective.colors?.checkout_nav_text_color ?? effectivePrimaryFg
            }
            onChange={(v, opts) => setColor("checkout_nav_text_color", v, opts)}
            onReset={() => setColor("checkout_nav_text_color", undefined)}
          />
          <div className="flex items-center justify-between gap-2 py-0.5">
            <div className="min-w-0 flex-1">
              <Label
                htmlFor="checkout-monochrome-emoji"
                className="text-xs font-medium"
              >
                Monochrome Nav Emoji
              </Label>
              <p className="text-[11px] leading-snug text-muted-foreground">
                Render checkout navbar step icons in monochrome
              </p>
            </div>
            <Switch
              id="checkout-monochrome-emoji"
              className="shrink-0"
              checked={Boolean(effective.colors?.checkout_nav_monochrome_emoji)}
              onCheckedChange={(checked) =>
                setColor(
                  "checkout_nav_monochrome_emoji",
                  checked ? true : undefined,
                )
              }
            />
          </div>
          <StudioColorField
            label="Subtitle Color"
            value={draft.colors?.checkout_subtitle_color}
            fallback={
              effective.colors?.checkout_subtitle_color ??
              (isDark ? "#a1a1aa" : "#71717a")
            }
            onChange={(v, opts) => setColor("checkout_subtitle_color", v, opts)}
            onReset={() => setColor("checkout_subtitle_color", undefined)}
          />
          <div className="flex items-center justify-between gap-2 py-0.5">
            <div className="min-w-0 flex-1">
              <Label
                htmlFor="checkout-watermark-visible"
                className="text-xs font-medium"
              >
                Show checkout watermark
              </Label>
              <p className="text-[11px] leading-snug text-muted-foreground">
                Display decorative step watermark behind checkout titles
              </p>
            </div>
            <Switch
              id="checkout-watermark-visible"
              className="shrink-0"
              checked={watermarkVisible}
              onCheckedChange={(checked) =>
                onChange((prev) => ({
                  ...prev,
                  checkout_watermark_visible: checked,
                }))
              }
            />
          </div>
          <div
            className={cn(!watermarkVisible && "opacity-50 transition-opacity")}
          >
            <StudioColorField
              label="Watermark Color"
              value={draft.colors?.checkout_watermark_color}
              fallback={
                effective.colors?.checkout_watermark_color ??
                (isDark ? "#27272a" : "#e4e4e7")
              }
              onChange={(v, opts) =>
                setColor("checkout_watermark_color", v, opts)
              }
              onReset={() => setColor("checkout_watermark_color", undefined)}
              disabled={!watermarkVisible}
            />
          </div>
          <StudioColorField
            label="Bottom Bar Background"
            value={draft.colors?.checkout_bottom_bar_bg_color}
            fallback={
              effective.colors?.checkout_bottom_bar_bg_color ??
              (isDark ? "#18181b" : "#ffffff")
            }
            onChange={(v, opts) =>
              setColor("checkout_bottom_bar_bg_color", v, opts)
            }
            onReset={() => setColor("checkout_bottom_bar_bg_color", undefined)}
          />
          <StudioColorField
            label="Bottom Bar Text"
            value={draft.colors?.checkout_bottom_bar_text_color}
            fallback={
              effective.colors?.checkout_bottom_bar_text_color ?? effectiveFg
            }
            onChange={(v, opts) =>
              setColor("checkout_bottom_bar_text_color", v, opts)
            }
            onReset={() =>
              setColor("checkout_bottom_bar_text_color", undefined)
            }
          />
          <StudioColorField
            label="Step Card Background"
            value={draft.colors?.card_background_color}
            fallback={
              effective.colors?.card_background_color ??
              effective.colors?.surface_color ??
              (isDark ? "#18181b" : "#ffffff")
            }
            onChange={(v, opts) => setColor("card_background_color", v, opts)}
            onReset={() => setColor("card_background_color", undefined)}
          />
          <StudioColorField
            label="Step Card Foreground"
            value={draft.colors?.card_foreground_color}
            fallback={effective.colors?.card_foreground_color ?? effectiveFg}
            onChange={(v, opts) => setColor("card_foreground_color", v, opts)}
            onReset={() => setColor("card_foreground_color", undefined)}
          />
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}
