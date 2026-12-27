export type ThemeMode = "light" | "dark"

export type ThemePresetId =
  | "clean_studio"
  | "editorial_serif"
  | "warm_organic"
  | "midnight_neon"
  | "brutalist_mono"
  | "festival_botanical"
  | "sunlit_mediterranean"
  | "civic_minimal"

export type TextureId =
  | "grain"
  | "dots"
  | "grid"
  | "topographic"
  | "paper"
  | "hatch"
  | "geometric"
  | "halftone"

export type GradientPresetId =
  | "aurora"
  | "mesh_soft"
  | "radial_glow"
  | "diagonal"
  | "sunset"
  | "spotlight"

export type BackgroundFillType =
  | "none"
  | "solid"
  | "gradient"
  | "texture"
  | "media"

export type BackgroundScale = "sm" | "md" | "lg"

export type BackgroundBlendMode =
  | "normal"
  | "multiply"
  | "overlay"
  | "soft-light"
  | "luminosity"

export type CardStyle =
  | "flat"
  | "bordered"
  | "elevated"
  | "glass"
  | "brutalist"

export type ButtonStyle = "solid" | "soft" | "outline" | "gradient"

export type BadgeStyle = "pill" | "rounded" | "square" | "outline"

export type ThemeDensity = "compact" | "comfortable" | "airy"

export type PortalShellLayout =
  | "sidebar"
  | "floating_sidebar"
  | "top_nav"
  | "icon_rail"

export type ContentWidth = "focused" | "standard" | "wide"

export type LoginLayout = "split" | "centered" | "minimal"

/** How the gathering's cover image renders beside the Portal Home hero card. */
export type HeroImageFit = "cover" | "contain" | "hidden"

export type HeadingTracking = "tight" | "normal" | "wide"

export type HeadingWeight = 500 | 600 | 700 | 800

export type CheckoutShell = "scrolly" | "stepper"
export type CheckoutSkin = "default" | "amanita"
export type CheckoutBackgroundContext = "checkout" | "groups" | "passes"

export interface ThemeColors {
  mode?: ThemeMode
  primary_color?: string
  primary_foreground_color?: string
  secondary_color?: string
  accent_color?: string
  // v2 surface & chrome overrides (optional; derived automatically when omitted)
  background_color?: string
  foreground_color?: string
  surface_color?: string
  surface_foreground_color?: string
  sidebar_background_color?: string
  sidebar_foreground_color?: string
  muted_color?: string
  muted_foreground_color?: string
  border_color?: string
  input_color?: string
  /** 0..100: softly tints neutral backgrounds with the primary hue in OKLCH. */
  surface_tint_intensity?: number
  // Checkout-specific v1/v2 surface overrides
  checkout_navbar_bg?: string
  checkout_subtitle_color?: string
  checkout_bottom_bar_bg_color?: string
  checkout_bottom_bar_text_color?: string
  checkout_watermark_color?: string
  checkout_nav_text_color?: string
  checkout_nav_monochrome_emoji?: boolean | string
  card_background_color?: string
  card_foreground_color?: string
}

export interface ThemeTypography {
  font_base_size?: string
  font_heading_scale?: number
  font_family?: string
  font_heading_family?: string
  font_mono_family?: string
  heading_weight?: HeadingWeight
  heading_tracking?: HeadingTracking
  uppercase_eyebrows?: boolean
}

export interface ThemeShape {
  radius?: string
  border_radius?: string
  card_style?: CardStyle
  button_style?: ButtonStyle
  badge_style?: BadgeStyle
  density?: ThemeDensity
}

export interface SurfaceBackground {
  type?: BackgroundFillType
  color?: string
  gradient_preset?: GradientPresetId
  gradient_intensity?: number
  texture?: TextureId
  texture_opacity?: number
  texture_scale?: BackgroundScale
  texture_tint?: string
  media_url?: string
  media_type?: "image" | "video"
  focal_point?: string
  overlay_color?: string
  overlay_opacity?: number
  overlay_vignette?: boolean
  blur_px?: number
  blend_mode?: BackgroundBlendMode
}

export interface ThemeBackgrounds {
  portal?: SurfaceBackground
  login?: SurfaceBackground
  hero?: SurfaceBackground
  checkout?: SurfaceBackground
  thank_you?: SurfaceBackground
}

export interface ThemeLayout {
  portal_shell?: PortalShellLayout
  content_width?: ContentWidth
  login_layout?: LoginLayout
  hero_image_fit?: HeroImageFit | null
}

export interface ThemeBranding {
  logo_light_url?: string
  logo_dark_url?: string
  favicon_url?: string
  login_headline?: string
  login_subtitle?: string
  footer_text?: string
}

export interface ThemeThankYou {
  title?: string
  description?: string
  background_color?: string
  background_image_url?: string
  text_color?: string
  accent_color?: string
  icon_name?: string
  icon_url?: string
  cta_label?: string
  cta_url?: string
  show_order_summary?: boolean
  [key: string]: unknown
}

export interface ThemeConfig {
  schema_version?: 1 | 2
  preset?: ThemePresetId
  colors?: ThemeColors & Record<string, string | number | boolean | undefined>
  typography?: ThemeTypography
  /** Legacy v1 top-level radius keys (still supported; mirrored into shape). */
  radius?: string
  border_radius?: string
  shape?: ThemeShape
  backgrounds?: ThemeBackgrounds
  layout?: ThemeLayout
  branding?: ThemeBranding
  checkout_shell?: CheckoutShell
  checkout_skin?: CheckoutSkin
  checkout_background_contexts?: CheckoutBackgroundContext[]
  /** When false, hides the decorative background watermark behind checkout titles. */
  checkout_watermark_visible?: boolean
  thank_you?: ThemeThankYou
  /** Optional sanitized custom CSS authored by admins or AI agents. */
  custom_css?: string
  /** Emergency kill-switch for custom_css (defaults to true when custom_css is set). */
  custom_css_enabled?: boolean
  [key: string]: unknown
}
