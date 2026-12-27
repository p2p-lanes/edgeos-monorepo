/**
 * Safe Google Fonts URL & CSS font-family builder shared between Portal and Backoffice.
 *
 * Family names arrive from database JSONB and are interpolated into URLs and
 * CSS declarations; invalid characters are rejected rather than escaped.
 */

const FAMILY_PATTERN = /^[A-Za-z0-9][A-Za-z0-9 ]{0,48}$/
const WEIGHTS = "wght@400;500;600;700;800"
const CSS_BASE = "https://fonts.googleapis.com/css2"

export function isValidFontFamily(value: unknown): value is string {
  return typeof value === "string" && FAMILY_PATTERN.test(value.trim())
}

function normalize(family: string): string {
  return family.trim().replace(/\s+/g, " ")
}

export function buildGoogleFontsUrl(
  families: readonly (string | undefined | null)[],
): string | null {
  const unique = Array.from(
    new Set(families.filter(isValidFontFamily).map(normalize)),
  )
  if (unique.length === 0) return null

  const params = unique
    .map((family) => `family=${family.replace(/ /g, "+")}:${WEIGHTS}`)
    .join("&")
  return `${CSS_BASE}?${params}&display=swap`
}

export function toCssFontFamily(
  family: string,
  fallback: "sans-serif" | "serif" | "monospace" = "sans-serif",
): string | null {
  if (!isValidFontFamily(family)) return null
  if (fallback === "monospace") {
    return `"${normalize(family)}", ui-monospace, SFMono-Regular, monospace`
  }
  return `"${normalize(family)}", system-ui, ${fallback}`
}
