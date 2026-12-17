import {
  type HeadingTracking,
  type HeadingWeight,
  mergeOntoResolvedTheme,
  parseColorToRgb,
  type ThemeColors,
  type ThemeConfig,
} from "@edgeos/shared-theme"

export interface FontPairing {
  id: string
  name: string
  vibe: string
  heading: string
  body: string
  mono?: string
  scale: number
  weight: HeadingWeight
  tracking: HeadingTracking
  uppercaseEyebrows?: boolean
}

export const CURATED_FONT_PAIRINGS: readonly FontPairing[] = [
  {
    id: "modern_clean",
    name: "Modern Studio",
    vibe: "Crisp sans-serif",
    heading: "Inter",
    body: "Inter",
    scale: 1.5,
    weight: 600,
    tracking: "tight",
  },
  {
    id: "editorial_literary",
    name: "Editorial Literary",
    vibe: "Warm serif + humanist",
    heading: "Fraunces",
    body: "Plus Jakarta Sans",
    scale: 1.75,
    weight: 600,
    tracking: "tight",
    uppercaseEyebrows: true,
  },
  {
    id: "organic_retreat",
    name: "Organic Retreat",
    vibe: "Display serif + soft sans",
    heading: "DM Serif Display",
    body: "DM Sans",
    scale: 1.75,
    weight: 500,
    tracking: "normal",
  },
  {
    id: "futuristic_tech",
    name: "Tech Kinetic",
    vibe: "Geometric + monospace",
    heading: "Space Grotesk",
    body: "Space Grotesk",
    mono: "JetBrains Mono",
    scale: 1.5,
    weight: 700,
    tracking: "tight",
    uppercaseEyebrows: true,
  },
  {
    id: "expressive_bold",
    name: "Bold Brutalist",
    vibe: "Expressive display + mono",
    heading: "Syne",
    body: "IBM Plex Mono",
    mono: "IBM Plex Mono",
    scale: 1.75,
    weight: 800,
    tracking: "tight",
    uppercaseEyebrows: true,
  },
  {
    id: "civic_summit",
    name: "Civic Summit",
    vibe: "Classic serif + readable sans",
    heading: "Source Serif 4",
    body: "Inter",
    scale: 1.5,
    weight: 600,
    tracking: "normal",
  },
] as const

export interface RadiusPreset {
  id: string
  label: string
  pxLabel: string
  radius: string
  borderRadius: string
}

export const SHAPE_RADIUS_PRESETS: readonly RadiusPreset[] = [
  {
    id: "sharp",
    label: "Sharp",
    pxLabel: "0px",
    radius: "0px",
    borderRadius: "0px",
  },
  {
    id: "subtle",
    label: "Subtle",
    pxLabel: "4px",
    radius: "4px",
    borderRadius: "6px",
  },
  {
    id: "rounded",
    label: "Rounded",
    pxLabel: "8px",
    radius: "8px",
    borderRadius: "12px",
  },
  {
    id: "soft",
    label: "Soft",
    pxLabel: "14px",
    radius: "14px",
    borderRadius: "20px",
  },
  {
    id: "pill",
    label: "Pill",
    pxLabel: "20px",
    radius: "20px",
    borderRadius: "24px",
  },
] as const

export type ThemeSectionKey =
  | "preset"
  | "colors"
  | "typography"
  | "backgrounds"
  | "layout"
  | "shape"
  | "branding"
  | "thank_you"
  | "custom_css"

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

function pruneValue(value: unknown): unknown {
  if (value === undefined) return undefined
  if (value === null) return null
  if (typeof value === "string") {
    const trimmed = value.trim()
    return trimmed === "" ? undefined : trimmed
  }
  if (typeof value === "number") {
    return Number.isFinite(value) ? value : undefined
  }
  if (typeof value === "boolean") {
    return value
  }
  if (Array.isArray(value)) {
    const cleaned = value
      .map((item) => pruneValue(item))
      .filter((item) => item !== undefined)
    return cleaned.length > 0 ? cleaned : undefined
  }
  if (isPlainObject(value)) {
    const out: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(value)) {
      const pruned = pruneValue(v)
      if (pruned !== undefined) {
        out[k] = pruned
      }
    }
    return Object.keys(out).length > 0 ? out : undefined
  }
  return value
}

/**
 * Normalizes a sparse ThemeConfig before sending to the backend:
 * removes empty strings and empty nested objects so strict Pydantic
 * validators never reject blank optional fields, preserves explicit nested
 * `null` suppressions, and returns `{}` (an intentional reset draft) when
 * no substantive overrides remain (`null` is reserved for `discard*ThemeDraft`).
 */
export function cleanThemeConfig(
  config: ThemeConfig | null | undefined,
): ThemeConfig {
  if (!config || !isPlainObject(config)) return {}
  const pruned = pruneValue(config)
  if (!isPlainObject(pruned)) return {}
  const substantiveKeys = Object.keys(pruned).filter(
    (k) => k !== "schema_version",
  )
  if (substantiveKeys.length === 0) return {}
  return {
    schema_version: 2,
    ...(pruned as ThemeConfig),
  }
}

/**
 * Computes the effective live ThemeConfig by merging inherited parent layers
 * with the current scope's draft layer.
 */
export function computeEffectiveTheme(
  inherited: ThemeConfig | null | undefined,
  layer: ThemeConfig | null | undefined,
): ThemeConfig {
  // `inherited` comes merged from the backend; expanding its preset again
  // would restore tokens a parent layer suppressed with `null`.
  return mergeOntoResolvedTheme(inherited ?? undefined, layer ?? undefined)
}

/** Returns true if this scope's sparse draft layer overrides anything. */
export function hasScopeOverrides(
  layer: ThemeConfig | null | undefined,
): boolean {
  return Object.keys(cleanThemeConfig(layer)).length > 0
}

/** Returns true if a specific section has local overrides in this scope. */
export function hasSectionOverride(
  layer: ThemeConfig | null | undefined,
  section: ThemeSectionKey,
): boolean {
  if (!layer) return false
  if (section === "colors") {
    return (
      pruneValue(layer.colors) !== undefined ||
      layer.checkout_watermark_visible !== undefined
    )
  }
  if (section === "shape") {
    return (
      pruneValue(layer.shape) !== undefined ||
      pruneValue(layer.radius) !== undefined ||
      pruneValue(layer.border_radius) !== undefined
    )
  }
  if (section === "layout") {
    return (
      pruneValue(layer.layout) !== undefined ||
      layer.checkout_shell !== undefined ||
      layer.checkout_skin !== undefined
    )
  }
  if (section === "custom_css") {
    return (
      pruneValue(layer.custom_css) !== undefined ||
      layer.custom_css_enabled !== undefined
    )
  }
  return pruneValue(layer[section]) !== undefined
}

/** Removes a single section's overrides from the current scope layer. */
export function resetSectionInLayer(
  layer: ThemeConfig,
  section: ThemeSectionKey,
): ThemeConfig {
  const next: ThemeConfig = { ...layer }
  delete next[section]
  if (section === "colors") {
    delete next.checkout_watermark_visible
  }
  if (section === "shape") {
    delete next.radius
    delete next.border_radius
  }
  if (section === "layout") {
    delete next.checkout_shell
    delete next.checkout_skin
  }
  if (section === "custom_css") {
    delete next.custom_css
    delete next.custom_css_enabled
  }
  return next
}

/** Applies a corner radius preset to `shape.radius` and `shape.border_radius` (without legacy top-level keys). */
export function applyRadiusPreset(
  prev: ThemeConfig,
  preset: Pick<RadiusPreset, "radius" | "borderRadius">,
): ThemeConfig {
  const next: ThemeConfig = {
    ...prev,
    shape: {
      ...(prev.shape ?? {}),
      radius: preset.radius,
      border_radius: preset.borderRadius,
    },
  }
  delete next.radius
  delete next.border_radius
  return next
}

/** Applies a curated font pairing, unconditionally setting `font_mono_family` so stale mono fonts clear. */
export function applyFontPairing(
  prev: ThemeConfig,
  pairing: FontPairing,
): ThemeConfig {
  return {
    ...prev,
    typography: {
      ...(prev.typography ?? {}),
      font_heading_family: pairing.heading,
      font_family: pairing.body,
      font_mono_family: pairing.mono,
      font_heading_scale: pairing.scale,
      heading_weight: pairing.weight,
      heading_tracking: pairing.tracking,
      uppercase_eyebrows: pairing.uppercaseEyebrows ?? false,
    },
  }
}

/** Updates or clears a color token inside `colors`. */
export function setColorIn<K extends keyof ThemeColors>(
  prev: ThemeConfig,
  key: K,
  value: ThemeColors[K] | undefined,
): ThemeConfig {
  const colors: NonNullable<ThemeConfig["colors"]> = { ...(prev.colors ?? {}) }
  if (value === undefined || value === "") {
    delete colors[key]
  } else {
    Object.assign(colors, { [key]: value })
  }
  return { ...prev, colors }
}

function stableStringify(value: unknown): string {
  if (value === null || typeof value !== "object") {
    return JSON.stringify(value)
  }
  if (Array.isArray(value)) {
    return `[${value.map((item) => stableStringify(item)).join(",")}]`
  }
  const obj = value as Record<string, unknown>
  const keys = Object.keys(obj)
    .filter((k) => obj[k] !== undefined)
    .sort()
  return `{${keys
    .map((k) => `${JSON.stringify(k)}:${stableStringify(obj[k])}`)
    .join(",")}}`
}

export function isThemeEqual(
  a: ThemeConfig | null | undefined,
  b: ThemeConfig | null | undefined,
): boolean {
  return (
    stableStringify(cleanThemeConfig(a)) ===
    stableStringify(cleanThemeConfig(b))
  )
}

export function normalizeRadiusPx(value: string | undefined): string {
  if (!value) return ""
  const trimmed = value.trim()
  if (trimmed.endsWith("rem")) {
    const rem = Number.parseFloat(trimmed)
    if (!Number.isNaN(rem)) return `${Math.round(rem * 16)}px`
  }
  return trimmed
}

// ─── RGBA Color Conversion Helpers ──────────────────────────────────────────

export interface ParsedRgba {
  hex: string
  alpha: number
  rgba: { r: number; g: number; b: number; a: number }
}

const DEFAULT_PARSED_RGBA: ParsedRgba = {
  hex: "#18181b",
  alpha: 1,
  rgba: { r: 24, g: 24, b: 27, a: 1 },
}

export function rgbToHex(r: number, g: number, b: number): string {
  const clamp = (n: number) => Math.max(0, Math.min(255, Math.round(n)))
  return `#${clamp(r).toString(16).padStart(2, "0")}${clamp(g)
    .toString(16)
    .padStart(2, "0")}${clamp(b).toString(16).padStart(2, "0")}`
}

function parseAlpha(trimmed: string): number {
  if (/^#[0-9a-fA-F]{8}$/.test(trimmed)) {
    return (
      Math.round((Number.parseInt(trimmed.slice(7, 9), 16) / 255) * 100) / 100
    )
  }
  const funcAlpha =
    /^(?:rgba|hsla)\([^,]+,[^,]+,[^,]+,\s*([0-9.]+%?)\s*\)$/i.exec(trimmed) ??
    /^(?:rgba?|hsla?)\([^/]+\/\s*([0-9.]+%?)\s*\)$/i.exec(trimmed)
  if (funcAlpha) {
    const raw = funcAlpha[1]
    const parsed = raw.endsWith("%")
      ? Number.parseFloat(raw) / 100
      : Number.parseFloat(raw)
    if (Number.isFinite(parsed)) {
      return Math.max(0, Math.min(1, parsed))
    }
  }
  return 1
}

export function parseColorString(color: string | undefined): ParsedRgba {
  if (!color) return DEFAULT_PARSED_RGBA
  const trimmed = color.trim()
  const rgb = parseColorToRgb(trimmed)
  if (!rgb) return DEFAULT_PARSED_RGBA
  const alpha = parseAlpha(trimmed)
  return {
    hex: rgbToHex(rgb.r, rgb.g, rgb.b),
    alpha,
    rgba: { r: rgb.r, g: rgb.g, b: rgb.b, a: alpha },
  }
}

export function buildColorString(hex: string, alpha: number): string {
  if (alpha >= 0.995) return hex.toLowerCase()
  const rgb = parseColorToRgb(hex) ?? DEFAULT_PARSED_RGBA.rgba
  return `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${Math.round(alpha * 100) / 100})`
}
