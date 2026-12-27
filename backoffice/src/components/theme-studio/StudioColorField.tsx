import {
  contrastRatio,
  meetsWcagAA,
  pickReadableForeground,
} from "@edgeos/shared-theme"
import { AlertTriangle, CheckCircle2, RotateCcw, Sparkles } from "lucide-react"
import { useCallback, useEffect, useState } from "react"
import { RgbaColorPicker } from "react-colorful"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { cn } from "@/lib/utils"
import { buildColorString, parseColorString, rgbToHex } from "./themeHelpers"
import type { ThemeHistorySetOptions } from "./useThemeHistory"

const FULL_HEX = /^#[0-9a-fA-F]{6}$/
const SHORT_OR_FULL_HEX = /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/

export interface StudioColorFieldProps {
  label: string
  description?: string
  /** Current value in this scope's sparse override layer (undefined = inherited/default). */
  value?: string
  /** Effective fallback color displayed in the swatch when `value` is unset. */
  fallback?: string
  onChange: (value: string, options?: ThemeHistorySetOptions) => void
  onReset?: () => void
  disabled?: boolean
  /** Optional contrast check against a paired color (e.g. text vs background). */
  contrastAgainst?: {
    color: string
    label?: string
    onAutoFix?: (fixedColor: string) => void
  }
}

export function StudioColorField({
  label,
  description,
  value,
  fallback = "#18181b",
  onChange,
  onReset,
  disabled,
  contrastAgainst,
}: StudioColorFieldProps) {
  const [open, setOpen] = useState(false)
  const displayValue = value || fallback
  const isOverridden = Boolean(value)
  const parsed = parseColorString(displayValue)
  const mergeKey = `color:${label}`

  const [hexDraft, setHexDraft] = useState(parsed.hex)
  useEffect(() => {
    setHexDraft(parsed.hex)
  }, [parsed.hex])

  const handleRgbaChange = useCallback(
    (rgba: { r: number; g: number; b: number; a: number }) => {
      const hex = rgbToHex(rgba.r, rgba.g, rgba.b)
      onChange(buildColorString(hex, rgba.a), { mergeKey })
    },
    [onChange, mergeKey],
  )

  const commitHexDraft = useCallback(
    (raw: string) => {
      const trimmed = raw.trim()
      const candidate = trimmed.startsWith("#") ? trimmed : `#${trimmed}`
      if (SHORT_OR_FULL_HEX.test(candidate)) {
        const expanded = parseColorString(candidate).hex
        setHexDraft(expanded)
        onChange(buildColorString(expanded, parsed.alpha), { mergeKey })
      } else {
        setHexDraft(parsed.hex)
      }
    },
    [onChange, parsed.alpha, parsed.hex, mergeKey],
  )

  const ratio = contrastAgainst
    ? contrastRatio(displayValue, contrastAgainst.color)
    : null
  const passesAA = contrastAgainst
    ? meetsWcagAA(displayValue, contrastAgainst.color)
    : null

  return (
    <div className="space-y-1.5">
      <div className="space-y-0.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-1.5">
            <Label className="text-xs font-medium text-foreground">
              {label}
            </Label>
            {isOverridden && (
              <span
                className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary"
                title="Custom override active"
              />
            )}
          </div>
          {isOverridden && onReset && !disabled && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-5 shrink-0 gap-1 px-1.5 text-[11px] text-muted-foreground hover:text-foreground"
              onClick={onReset}
              aria-label={`Reset ${label}`}
              title="Reset to inherited default"
            >
              <RotateCcw className="h-3 w-3" />
              <span>Reset</span>
            </Button>
          )}
        </div>
        {description && (
          <p className="text-[11px] leading-snug text-muted-foreground">
            {description}
          </p>
        )}
      </div>

      <div className="flex min-w-0 items-center gap-2">
        <Popover open={open} onOpenChange={setOpen}>
          <PopoverTrigger asChild disabled={disabled}>
            <button
              type="button"
              aria-label={`Pick color for ${label}`}
              className="relative h-8 w-8 shrink-0 cursor-pointer overflow-hidden rounded-md border shadow-xs transition-transform hover:scale-105 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span
                className="absolute inset-0"
                style={{
                  backgroundImage:
                    "repeating-conic-gradient(#d4d4d8 0% 25%, #ffffff 0% 50%)",
                  backgroundSize: "8px 8px",
                }}
              />
              <span
                className="absolute inset-0"
                style={{ backgroundColor: displayValue }}
              />
            </button>
          </PopoverTrigger>
          <PopoverContent className="w-auto p-3" align="start">
            <div className="flex flex-col gap-3">
              <RgbaColorPicker
                color={parsed.rgba}
                onChange={handleRgbaChange}
                style={{ width: "220px" }}
              />
              <div className="flex items-center gap-2">
                <Input
                  aria-label={`${label} hex color`}
                  value={hexDraft}
                  onChange={(e) => {
                    const next = e.target.value
                    setHexDraft(next)
                    const trimmed = next.trim()
                    if (FULL_HEX.test(trimmed)) {
                      onChange(buildColorString(trimmed, parsed.alpha), {
                        mergeKey,
                      })
                    }
                  }}
                  onBlur={() => commitHexDraft(hexDraft)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      commitHexDraft(hexDraft)
                    }
                  }}
                  className="h-7 flex-1 font-mono text-xs"
                  placeholder="#18181b"
                  maxLength={7}
                />
                <span className="whitespace-nowrap font-mono text-xs text-muted-foreground">
                  {Math.round(parsed.alpha * 100)}%
                </span>
              </div>
            </div>
          </PopoverContent>
        </Popover>

        <Input
          value={value ?? ""}
          placeholder={fallback}
          onChange={(e) => onChange(e.target.value, { mergeKey })}
          disabled={disabled}
          aria-label={`${label} color value`}
          className={cn(
            "h-8 min-w-0 flex-1 font-mono text-xs",
            !isOverridden && "text-muted-foreground",
          )}
        />
      </div>

      {contrastAgainst && ratio !== null && passesAA !== null && (
        <ContrastBadge
          ratio={ratio}
          passesAA={passesAA}
          label={contrastAgainst.label}
          onAutoFix={
            !passesAA && contrastAgainst.onAutoFix
              ? () => {
                  const fixed = pickReadableForeground(contrastAgainst.color)
                  contrastAgainst.onAutoFix?.(fixed)
                }
              : undefined
          }
        />
      )}
    </div>
  )
}

export function ContrastBadge({
  ratio,
  passesAA,
  label,
  onAutoFix,
}: {
  ratio: number
  passesAA: boolean
  label?: string
  onAutoFix?: () => void
}) {
  const ratioText = `${ratio.toFixed(1)}:1`
  const fullSummary = label ? `${ratioText} ${label}` : ratioText

  return (
    <div
      className={cn(
        "flex items-center justify-between gap-2 overflow-hidden rounded-md border px-2.5 py-1.5 text-[11px]",
        passesAA
          ? "border-emerald-500/30 bg-emerald-500/5 text-emerald-700 dark:text-emerald-400"
          : "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300",
      )}
    >
      <div className="flex min-w-0 flex-1 items-center gap-1.5">
        {passesAA ? (
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
        ) : (
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
        )}
        <span className="shrink-0 whitespace-nowrap font-medium">
          {passesAA ? "AA ✓" : "Low"}
        </span>
        <span className="min-w-0 flex-1 opacity-80" title={fullSummary}>
          <span className="font-mono">{ratioText}</span>
          {label ? ` ${label}` : ""}
        </span>
      </div>
      {!passesAA && onAutoFix && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="h-5 shrink-0 gap-1 whitespace-nowrap border-amber-500/50 bg-background px-1.5 text-[10px] font-medium hover:bg-amber-500/10"
          onClick={onAutoFix}
        >
          <Sparkles className="h-2.5 w-2.5 shrink-0" />
          Auto-fix
        </Button>
      )}
    </div>
  )
}
