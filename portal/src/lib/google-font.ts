/**
 * Google Fonts loading for admin-configured theme fonts.
 *
 * The implementation lives in `@edgeos/shared-theme` so the portal and the
 * backoffice validate family names identically (they arrive from the database
 * and end up in both a URL and a CSS declaration). Re-exported here so
 * existing `@/lib/google-font` imports keep working.
 */
export {
  buildGoogleFontsUrl,
  isValidFontFamily,
  toCssFontFamily,
} from "@edgeos/shared-theme"
