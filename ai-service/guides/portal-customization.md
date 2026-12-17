---
name: portal-customization
description: Customize the attendee portal and checkout appearance using the Theme Studio (presets, colors, typography, backgrounds, layouts, branding, and Advanced Custom CSS).
triggers: theme,portal customization,theme studio,custom css,css,colors,color palette,dark mode,light mode,surface tint,fonts,typography,font pairing,background,texture,gradient,layout,sidebar,top nav,card style,button style,badge style,watermark,radius,preset,branding,logo,favicon,thank you page,publish theme,draft theme,tema,personalizar portal,colores,tipografia
routes: /theme
roles: admin
---
**Where:** Sidebar → "Gathering Management" → "Theme" ([Theme](/theme)).

**Requires:** Admin or superadmin.

**Inheritance & Draft/Publish flow:**
Themes cascade across three tiers from broadest to most specific:
`Organization Defaults → Gathering → Sales Flow Checkout`
- Higher tiers inherit every unset token from parent tiers and only store their own sparse overrides. Resetting a section returns it to the inherited value.
- Edits are saved as a **Draft** first so you can preview safely in **Live Portal** or **Instant Stage** before clicking **Publish** to make them live for attendees. **Discard Draft** reverts unpublished edits. Published changes show up on the next page load.

Use the preview page selector for Portal Home, Login, Application Form, Passes & Tickets, Events & Schedule, Attendee Directory, Checkout, Thank-You Page, or Coming Soon. Switch between desktop and mobile to review the layout. Instant Stage adjusts the grids to the preview pane. Drag the divider to resize the inspector and preview. On narrow workspaces, the inspector sits above the preview.

**Studio tabs & built-in controls:**
- **Presets:** 8 curated starting points — `clean_studio` (Clean Studio), `editorial_serif` (Editorial Serif), `warm_organic` (Warm Organic), `midnight_neon` (Midnight Neon), `brutalist_mono` (Brutalist Mono), `festival_botanical` (Festival Botanical), `sunlit_mediterranean` (Sunlit Mediterranean), `civic_minimal` (Civic Minimal).
- **Quick Setup:** Fast mode switch, brand primary/accent colors, font pairing, and corner radius.
- **Customize → Colors:** Light/dark `mode`, `primary_color`, `primary_foreground_color`, `secondary_color`, `accent_color`, optional surface/sidebar/border overrides, `surface_tint_intensity` (0–100, softly tints neutral surfaces with the primary hue), and collapsible **Checkout Surfaces** including the **Show checkout watermark** toggle (`checkout_watermark_visible`, defaults to `true`; setting `false` hides the decorative step watermark and disables the watermark color picker). The watermark text itself is set per step in the ticketing step editor: left empty, it repeats the step title, and it always takes the title's casing).
- **Customize → Typography:** Curated Google Font pairings or custom `font_family`, `font_heading_family`, `font_mono_family`, `font_base_size`, `font_heading_scale`, `heading_weight` (500–800), `heading_tracking` (`tight`, `normal`, `wide`), and `uppercase_eyebrows`.
- **Customize → Backgrounds:** Per-surface backdrops (`portal`, `login`, `hero`, `checkout`, `thank_you` — all 5 live in both the Portal and Studio Preview) supporting `none`, `solid`, `gradient` (`aurora`, `mesh_soft`, `radial_glow`, `diagonal`, `sunset`, `spotlight`), `texture` (`grain`, `dots`, `grid`, `topographic`, `paper`, `hatch`, `geometric`, `halftone`), or `media` (image/video with focal point, blur, overlay, vignette).
- **Customize → Layout:** `portal_shell` (`sidebar`, `floating_sidebar`, `icon_rail`; the sidebar always stays on the left. Older themes saved with `top_nav` still render, but the Studio no longer offers it), `content_width` (`focused`, `standard`, `wide`), `login_layout` (`split`, `centered`, `minimal`), **Hero Image** `hero_image_fit` (`cover` fills and crops the gathering image beside the Portal Home card, the default; `contain`, shown as Fit, shows the whole image with padding, best for isolated illustrations; `hidden`, shown as Hide, drops the image panel so the card text spans the full width while the gathering image still shows in the switcher and ticket cards), plus checkout shell (`scrolly`, `stepper`) and skin (`default`, `amanita`).
- **Customize → Shape:** Control `--radius` and card `--border-radius`, `card_style` (`flat`, `bordered`, `elevated`, `glass`, `brutalist`), `button_style` (`solid`, `soft`, `outline`, `gradient`), `badge_style` (`pill`, `rounded`, `square`, `outline`), and `density` (`compact`, `comfortable`, `airy`).
- **Customize → Brand & Thank-You:** Light/dark logos (`branding.logo_light_url` / `branding.logo_dark_url`), favicon, login headline/subtitle, footer text (`branding.footer_text`), and thank-you page copy/colors — logos, footer text, and all 5 surface backgrounds render live in both the Portal and Studio Preview.

**Advanced Custom CSS (`Customize → CSS`):**
- Use the Monaco CSS editor, **Upload `.css`** / **Download `.css`** (`edgeos-theme.css`), starter snippets, or the **Enable Custom CSS** switch (instant kill-switch without deleting rules).
- Maximum size is **50,000 UTF-8 bytes**. The sanitizer strips disallowed patterns (`@import`, `<script>`, `</style>`, `expression()`, `javascript:`, `vbscript:`, `behavior:`, `-moz-binding:`, `[value=...]` attribute selectors on any element, `image-set()`, and non-`https://`/relative `url()` references).
- Always target the stable `data-edgeos-part` hooks and reference theme CSS custom properties instead of brittle Tailwind utility classes or hardcoded colors so light/dark modes stay legible.
- Custom CSS is injected unlayered so `[data-edgeos-part="..."]` rules cleanly beat built-in `:where(...)` and `@layer` styles without needing `!important` or specificity hacks.

**Stable CSS hooks (`[data-edgeos-part="..."]`):**
- `[data-edgeos-part="sidebar"]` — Left navigation sidebar container
- `[data-edgeos-part="header"]` — Top sticky header bar inside the portal/checkout
- `[data-edgeos-part="top-nav"]` — Horizontal navigation bar (Top Nav shell)
- `[data-edgeos-part="main"]` — Primary scrollable content area
- `[data-edgeos-part="background-layer"]` — Texture, gradient, or media backdrop
- `[data-edgeos-part="card"]` — All portal card containers
- `[data-edgeos-part="event-card"]` — Main gathering cover card on Portal Home
- `[data-edgeos-part="event-card-image"]` — Cover image panel beside the gathering hero card on Portal Home (absent when `layout.hero_image_fit` is `hidden`)
- `[data-edgeos-part="button-primary"]` — Primary call-to-action buttons
- `[data-edgeos-part="badge"]` — Status pills and category badges across the portal
- `[data-edgeos-part="login-page"]` — Authentication page root container
- `[data-edgeos-part="login-card"]` — Authentication form panel/card
- `[data-edgeos-part="nav-item"]` — Sidebar and top-nav navigation links
- `[data-edgeos-part="page-title"]` — Primary page and gathering headings
- `[data-edgeos-part="eyebrow"]` — Section headers and small category eyebrows
- `[data-edgeos-part="input"]` — Text inputs across login, forms, search, and schema-generated checkout buyer fields
- `[data-edgeos-part="footer"]` — Optional custom branding footer bar
- `[data-edgeos-part="checkout-page"]` — Checkout shell root container
- `[data-edgeos-part="checkout-step"]` — Combined checkout step selector (legacy; prefer `checkout-step-pill` / `checkout-step-header`)
- `[data-edgeos-part="checkout-step-pill"]` — Top step navigation buttons/pills in checkout
- `[data-edgeos-part="checkout-step-header"]` — Section heading containers inside checkout steps
- `[data-edgeos-part="checkout-watermark"]` — Decorative background watermark behind checkout titles
- `[data-edgeos-part="checkout-card"]` — Ticket, form, and summary cards in checkout
- `[data-edgeos-part="checkout-cta"]` — Floating bottom-bar primary continue/checkout button
- `[data-edgeos-part="checkout-back"]` — Back navigation control in checkout
- `[data-edgeos-part="sidebar-header"]` — Top popup/organization switcher area in the sidebar
- `[data-edgeos-part="popup-switcher-icon"]` — Gathering icon box in the sidebar switcher. It has no frame by default; to frame an opaque icon that blends into the sidebar, add e.g. `[data-edgeos-part="popup-switcher-icon"] { box-shadow: 0 0 0 1px var(--sidebar-border); }`
- `[data-edgeos-part="sidebar-footer"]` — Bottom links and profile area in the sidebar

**Available CSS custom properties:**
- Brand & surfaces: `--primary`, `--primary-foreground`, `--secondary`, `--secondary-foreground`, `--accent`, `--accent-foreground`, `--background`, `--foreground`, `--card`, `--card-foreground`, `--muted`, `--muted-foreground`, `--border`, `--input`, `--ring`
- Sidebar: `--sidebar`, `--sidebar-foreground`, `--sidebar-primary`, `--sidebar-primary-foreground`, `--sidebar-accent`, `--sidebar-border`
- Shape & layout: `--radius`, `--border-radius`, `--portal-content-max-width`
- Typography: `--theme-font-family`, `--theme-font-heading-family`, `--theme-font-mono-family`, `--theme-font-base-size`, `--theme-font-heading-scale`, `--theme-heading-weight`, `--theme-heading-tracking`
- Checkout: `--checkout-navbar-bg`, `--checkout-title`, `--checkout-subtitle`, `--checkout-button`, `--checkout-button-title`, `--checkout-bottom-bar-bg`, `--checkout-bottom-bar-text`, `--step-card-bg`, `--step-card-fg`

**Gotchas:**
- Only admins and superadmins can edit themes; operators cannot open Theme Studio edits.
- Never use `@import` for external fonts in Custom CSS — pick Google Fonts in **Customize → Typography** instead.
- When you style `[data-edgeos-part="nav-item"]:hover`, give the active item (`[aria-current="page"]` / `[data-active="true"]`) a selector at least as specific, for example by also listing it with `:hover`. Otherwise the hover style replaces the active one while the pointer is on the current page's item.
- Use `color-mix(in oklab, var(--primary) 25%, transparent)` for glows and tints so custom CSS adapts automatically when brand colors change.
