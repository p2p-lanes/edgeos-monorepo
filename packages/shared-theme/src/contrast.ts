/**
 * WCAG 2.1 color parsing, relative luminance, contrast ratio, and readable
 * foreground selection. Pure TypeScript with zero DOM dependencies.
 */

export interface RgbColor {
  r: number
  g: number
  b: number
}

const HEX_SHORT = /^#([0-9a-f]{3})$/i
const HEX_LONG = /^#([0-9a-f]{6})([0-9a-f]{2})?$/i
const RGB_FUNC =
  /^rgba?\(\s*(\d{1,3})\s*[,\s]\s*(\d{1,3})\s*[,\s]\s*(\d{1,3})/i
const HSL_FUNC =
  /^hsla?\(\s*(-?\d+(?:\.\d+)?)(?:deg)?\s*[,\s]\s*(\d+(?:\.\d+)?)%\s*[,\s]\s*(\d+(?:\.\d+)?)%/i

function hslToRgb(h: number, sPct: number, lPct: number): RgbColor {
  const hue = ((h % 360) + 360) % 360
  const s = Math.max(0, Math.min(100, sPct)) / 100
  const l = Math.max(0, Math.min(100, lPct)) / 100
  const c = (1 - Math.abs(2 * l - 1)) * s
  const x = c * (1 - Math.abs(((hue / 60) % 2) - 1))
  const m = l - c / 2
  let r = 0
  let g = 0
  let b = 0
  if (hue < 60) [r, g, b] = [c, x, 0]
  else if (hue < 120) [r, g, b] = [x, c, 0]
  else if (hue < 180) [r, g, b] = [0, c, x]
  else if (hue < 240) [r, g, b] = [0, x, c]
  else if (hue < 300) [r, g, b] = [x, 0, c]
  else [r, g, b] = [c, 0, x]
  return {
    r: Math.round((r + m) * 255),
    g: Math.round((g + m) * 255),
    b: Math.round((b + m) * 255),
  }
}

export function parseColorToRgb(input: string | undefined): RgbColor | null {
  if (!input) return null
  const trimmed = input.trim()

  const shortMatch = HEX_SHORT.exec(trimmed)
  if (shortMatch) {
    const hex = shortMatch[1]
    return {
      r: Number.parseInt(hex[0] + hex[0], 16),
      g: Number.parseInt(hex[1] + hex[1], 16),
      b: Number.parseInt(hex[2] + hex[2], 16),
    }
  }

  const longMatch = HEX_LONG.exec(trimmed)
  if (longMatch) {
    const hex = longMatch[1]
    return {
      r: Number.parseInt(hex.slice(0, 2), 16),
      g: Number.parseInt(hex.slice(2, 4), 16),
      b: Number.parseInt(hex.slice(4, 6), 16),
    }
  }

  const rgbMatch = RGB_FUNC.exec(trimmed)
  if (rgbMatch) {
    const r = Number.parseInt(rgbMatch[1], 10)
    const g = Number.parseInt(rgbMatch[2], 10)
    const b = Number.parseInt(rgbMatch[3], 10)
    if (r <= 255 && g <= 255 && b <= 255) {
      return { r, g, b }
    }
  }

  const hslMatch = HSL_FUNC.exec(trimmed)
  if (hslMatch) {
    return hslToRgb(
      Number.parseFloat(hslMatch[1]),
      Number.parseFloat(hslMatch[2]),
      Number.parseFloat(hslMatch[3]),
    )
  }

  return null
}

function linearizeChannel(channel255: number): number {
  const s = channel255 / 255
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
}

export function relativeLuminance(rgb: RgbColor): number {
  return (
    0.2126 * linearizeChannel(rgb.r) +
    0.7152 * linearizeChannel(rgb.g) +
    0.0722 * linearizeChannel(rgb.b)
  )
}

export function contrastRatio(colorA: string, colorB: string): number | null {
  const a = parseColorToRgb(colorA)
  const b = parseColorToRgb(colorB)
  if (!a || !b) return null
  const lumA = relativeLuminance(a)
  const lumB = relativeLuminance(b)
  const lighter = Math.max(lumA, lumB)
  const darker = Math.min(lumA, lumB)
  return (lighter + 0.05) / (darker + 0.05)
}

export function meetsWcagAA(
  foreground: string,
  background: string,
  largeText = false,
): boolean | null {
  const ratio = contrastRatio(foreground, background)
  if (ratio === null) return null
  return ratio >= (largeText ? 3.0 : 4.5)
}

/**
 * Picks white (`#ffffff`) or near-black (`#0f172a`) for maximum contrast
 * against `background`. Falls back to `#ffffff` when `background` is not a
 * parseable hex/rgb value (e.g. oklch).
 */
export function pickReadableForeground(
  background: string | undefined,
  lightCandidate = "#ffffff",
  darkCandidate = "#0f172a",
): string {
  if (!background) return lightCandidate
  const lightRatio = contrastRatio(lightCandidate, background)
  const darkRatio = contrastRatio(darkCandidate, background)
  if (lightRatio === null || darkRatio === null) return lightCandidate
  return darkRatio > lightRatio ? darkCandidate : lightCandidate
}
