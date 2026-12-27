import type { ThemeThankYou } from "@edgeos/shared-theme"

/**
 * The nested shape the checkout runtime and the Theme Studio panel write
 * (`background.color`, `cta.label`, `icon.show`).
 */
interface NestedThankYou {
  background?: { color?: string; image_url?: string }
  icon?: { show?: boolean; color?: string; name?: string; url?: string }
  cta?: { show?: boolean; label?: string; url?: string }
}

export interface ThankYouConfig {
  title?: string
  description?: string
  backgroundColor?: string
  backgroundImageUrl?: string
  textColor?: string
  accentColor?: string
  iconShow?: boolean
  iconColor?: string
  iconName?: string
  iconUrl?: string
  ctaShow?: boolean
  ctaLabel?: string
  ctaUrl?: string
  /** Undefined when neither shape sets it, so each screen keeps its default. */
  showOrderSummary?: boolean
}

function text(value: unknown): string | undefined {
  return typeof value === "string" && value.trim() !== "" ? value : undefined
}

function flag(value: unknown): boolean | undefined {
  return typeof value === "boolean" ? value : undefined
}

function asObject<T>(value: unknown): T | undefined {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as T)
    : undefined
}

/**
 * Normalizes `theme_config.thank_you` from either shape: the nested one
 * (`background.color`, `cta.label`, `icon.show`) and the flat v2 fields
 * (`background_color`, `cta_label`, `icon_name`…) that agents and the API
 * write. When both set a field, the nested value wins, since the Studio
 * panel edits the nested shape. Used by the real thank-you page and by the
 * Studio preview so both render the same configuration.
 */
export function readThankYouConfig(raw: unknown): ThankYouConfig {
  const flat = asObject<ThemeThankYou>(raw) ?? {}
  const nested = flat as NestedThankYou
  const background = asObject<NestedThankYou["background"]>(nested.background)
  const icon = asObject<NestedThankYou["icon"]>(nested.icon)
  const cta = asObject<NestedThankYou["cta"]>(nested.cta)

  return {
    title: text(flat.title),
    description: text(flat.description),
    backgroundColor: text(background?.color) ?? text(flat.background_color),
    backgroundImageUrl:
      text(background?.image_url) ?? text(flat.background_image_url),
    textColor: text(flat.text_color),
    accentColor: text(flat.accent_color),
    iconShow: flag(icon?.show),
    iconColor: text(icon?.color),
    iconName: text(icon?.name) ?? text(flat.icon_name),
    iconUrl: text(icon?.url) ?? text(flat.icon_url),
    ctaShow: flag(cta?.show),
    ctaLabel: text(cta?.label) ?? text(flat.cta_label),
    ctaUrl: text(cta?.url) ?? text(flat.cta_url),
    showOrderSummary: flag(flat.show_order_summary),
  }
}
