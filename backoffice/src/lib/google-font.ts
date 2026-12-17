/**
 * Google Fonts helpers for the theme editor's font picker.
 *
 * Validation and CSS font-family formatting are shared via `@edgeos/shared-theme`;
 * this module adds the lightweight weight-400 preview stylesheet URL builder used
 * by `GoogleFontPicker`.
 */

import { isValidFontFamily, toCssFontFamily } from "@edgeos/shared-theme"

export { isValidFontFamily, toCssFontFamily }

const CSS_BASE = "https://fonts.googleapis.com/css2"

function normalize(family: string): string {
  return family.trim().replace(/\s+/g, " ")
}

/**
 * Stylesheet URL for previewing a batch of families in the picker list.
 *
 * Only weight 400 — the picker shows one line of text per family, and asking
 * for four weights across a screenful of rows would multiply the download for
 * no visible gain. The portal asks for the full range separately.
 */
export function buildPreviewStylesheetUrl(
  families: readonly string[],
): string | null {
  const unique = Array.from(
    new Set(families.filter(isValidFontFamily).map(normalize)),
  )
  if (unique.length === 0) return null

  const params = unique
    .map((family) => `family=${family.replace(/ /g, "+")}:wght@400`)
    .join("&")
  return `${CSS_BASE}?${params}&display=swap`
}
