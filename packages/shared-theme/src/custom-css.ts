/**
 * Stable DOM hook catalog and Custom CSS sanitizer shared across Portal,
 * Backoffice Studio, and AI agents (Ask EdgeOS).
 */

export const MAX_CUSTOM_CSS_BYTES = 50_000

export interface EdgeosCssHook {
  selector: string
  label: string
  description: string
}

export const EDGEOS_CSS_HOOKS: readonly EdgeosCssHook[] = [
  {
    selector: '[data-edgeos-part="sidebar"]',
    label: "Sidebar",
    description: "Left navigation sidebar container",
  },
  {
    selector: '[data-edgeos-part="header"]',
    label: "Header Bar",
    description: "Top sticky header bar inside the portal",
  },
  {
    selector: '[data-edgeos-part="top-nav"]',
    label: "Top Navigation",
    description: "Horizontal navigation bar (Top Nav shell)",
  },
  {
    selector: '[data-edgeos-part="main"]',
    label: "Main Canvas",
    description: "Primary scrollable content area",
  },
  {
    selector: '[data-edgeos-part="background-layer"]',
    label: "Background Layer",
    description: "Texture, gradient, or media backdrop",
  },
  {
    selector: '[data-edgeos-part="card"]',
    label: "Cards",
    description: "All portal card containers",
  },
  {
    selector: '[data-edgeos-part="event-card"]',
    label: "Gathering Hero Card",
    description: "Main gathering cover card on Portal Home",
  },
  {
    selector: '[data-edgeos-part="event-card-image"]',
    label: "Gathering Hero Image",
    description:
      "Cover image panel beside the gathering hero card on Portal Home",
  },
  {
    selector: '[data-edgeos-part="button-primary"]',
    label: "Primary Buttons",
    description: "Primary call-to-action buttons",
  },
  {
    selector: '[data-edgeos-part="badge"]',
    label: "Status Badges",
    description: "Status pills and category badges across the portal",
  },
  {
    selector: '[data-edgeos-part="login-page"]',
    label: "Login Page",
    description: "Authentication page root container",
  },
  {
    selector: '[data-edgeos-part="login-card"]',
    label: "Login Card",
    description: "Authentication form panel/card",
  },
  {
    selector: '[data-edgeos-part="nav-item"]',
    label: "Nav Items",
    description: "Sidebar and top-nav navigation links",
  },
  {
    selector: '[data-edgeos-part="page-title"]',
    label: "Page Titles",
    description: "Primary page and gathering headings",
  },
  {
    selector: '[data-edgeos-part="eyebrow"]',
    label: "Eyebrow Labels",
    description: "Section headers and small category eyebrows",
  },
  {
    selector: '[data-edgeos-part="input"]',
    label: "Form Inputs",
    description: "Text inputs across login, forms, and search",
  },
  {
    selector: '[data-edgeos-part="footer"]',
    label: "Portal Footer",
    description: "Optional custom branding footer bar",
  },
  {
    selector: '[data-edgeos-part="checkout-page"]',
    label: "Checkout Root",
    description: "Checkout shell root container",
  },
  {
    selector: '[data-edgeos-part="checkout-step"]',
    label: "Checkout Steps (Legacy)",
    description: "Combined checkout step selector (prefer pill/header below)",
  },
  {
    selector: '[data-edgeos-part="checkout-step-pill"]',
    label: "Checkout Step Pills",
    description: "Top step navigation buttons/pills in checkout",
  },
  {
    selector: '[data-edgeos-part="checkout-step-header"]',
    label: "Checkout Step Headers",
    description: "Section heading containers inside checkout steps",
  },
  {
    selector: '[data-edgeos-part="checkout-watermark"]',
    label: "Checkout Watermark",
    description: "Decorative background watermark behind checkout titles",
  },
  {
    selector: '[data-edgeos-part="checkout-card"]',
    label: "Checkout Cards",
    description: "Ticket, form, and summary cards in checkout",
  },
  {
    selector: '[data-edgeos-part="checkout-cta"]',
    label: "Checkout Continue CTA",
    description: "Floating bottom-bar primary continue/checkout button",
  },
  {
    selector: '[data-edgeos-part="checkout-back"]',
    label: "Checkout Back Link",
    description: "Back navigation control in checkout",
  },
  {
    selector: '[data-edgeos-part="sidebar-header"]',
    label: "Sidebar Header",
    description: "Top popup/organization switcher area in the sidebar",
  },
  {
    selector: '[data-edgeos-part="popup-switcher-icon"]',
    label: "Popup Switcher Icon",
    description:
      "Gathering icon box in the sidebar switcher (no frame by default)",
  },
  {
    selector: '[data-edgeos-part="sidebar-footer"]',
    label: "Sidebar Footer",
    description: "Bottom links and profile area in the sidebar",
  },
] as const

export interface CustomCssSanitizeResult {
  css: string
  warnings: string[]
}

const DISALLOWED_PATTERNS: readonly { pattern: RegExp; reason: string }[] = [
  { pattern: /<\/style/gi, reason: "Removed closing </style> tag" },
  { pattern: /<script/gi, reason: "Removed <script> tag" },
  { pattern: /@import\b[^;]*;?/gi, reason: "Removed @import rule" },
  { pattern: /expression\s*\(/gi, reason: "Removed legacy expression()" },
  { pattern: /javascript\s*:/gi, reason: "Removed javascript: URI" },
  { pattern: /vbscript\s*:/gi, reason: "Removed vbscript: URI" },
  {
    pattern: /(^|[;{\s])behavior\s*:/gi,
    reason: "Removed legacy behavior property",
  },
  {
    pattern: /(^|[;{\s])-moz-binding\s*:/gi,
    reason: "Removed -moz-binding property",
  },
  {
    // Any `[value…=]` selector (input[value^=], *[value^=], :is([value^=]))
    // can leak typed input through url() fetches.
    pattern: /\[\s*value\s*[\^$*~|]?=/gi,
    reason: "Removed [value] attribute selector",
  },
  {
    // image-set() accepts bare strings, which skip the url() checks below.
    pattern: /image-set\s*\(/gi,
    reason: "Removed image-set()",
  },
]

/** Bounds the fixpoint loop; real CSS settles in one or two passes. */
const MAX_SANITIZE_PASSES = 10

const utf8Encoder = new TextEncoder()

export function getUtf8ByteLength(value: string): number {
  return utf8Encoder.encode(value).length
}

function truncateToUtf8Bytes(value: string, maxBytes: number): string {
  if (getUtf8ByteLength(value) <= maxBytes) return value
  let low = 0
  let high = value.length
  while (low < high) {
    const mid = Math.ceil((low + high) / 2)
    if (getUtf8ByteLength(value.slice(0, mid)) <= maxBytes) {
      low = mid
    } else {
      high = mid - 1
    }
  }
  return value.slice(0, low)
}

export function isSafeMediaUrl(url: string | undefined | null): boolean {
  if (!url || typeof url !== "string") return false
  const trimmed = url.trim()
  if (!trimmed) return false
  if (trimmed.startsWith("/") && !trimmed.startsWith("//")) return true
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol === "https:") return Boolean(parsed.hostname)
    if (parsed.protocol === "http:") {
      return (
        parsed.hostname === "localhost" ||
        parsed.hostname === "127.0.0.1" ||
        parsed.hostname.endsWith(".localhost")
      )
    }
    return false
  } catch {
    return false
  }
}

/**
 * Sanitizes admin/agent-authored Custom CSS for safe injection into a
 * `<style>` tag. Backend enforces the authoritative validation on save; this
 * keeps live `postMessage` previews and SSR safe too.
 */
export function sanitizeCustomCss(
  rawCss: string | undefined | null,
): CustomCssSanitizeResult {
  if (!rawCss || typeof rawCss !== "string") {
    return { css: "", warnings: [] }
  }

  const warnings: string[] = []
  let css = rawCss
  if (getUtf8ByteLength(rawCss) > MAX_CUSTOM_CSS_BYTES) {
    css = truncateToUtf8Bytes(rawCss, MAX_CUSTOM_CSS_BYTES)
    warnings.push(`Truncated CSS to ${MAX_CUSTOM_CSS_BYTES} UTF-8 bytes`)
  }

  // Removing one pattern can join its neighbours into another forbidden
  // string ("</sty</styl" + "e>"), so repeat until nothing changes.
  for (let pass = 0; pass < MAX_SANITIZE_PASSES; pass++) {
    const before = css
    for (const { pattern, reason } of DISALLOWED_PATTERNS) {
      pattern.lastIndex = 0
      if (pattern.test(css)) {
        if (!warnings.includes(reason)) warnings.push(reason)
        css = css.replace(pattern, (_match, prefix) =>
          typeof prefix === "string" ? prefix : "",
        )
      }
    }
    if (css === before) break
  }

  // Strip non-https/localhost url(...) references
  css = css.replace(/url\(\s*(['"]?)([^)'"]+)\1\s*\)/gi, (match, _q, rawUrl) => {
    if (isSafeMediaUrl(String(rawUrl))) {
      return match
    }
    warnings.push("Removed disallowed url() reference")
    return "none"
  })

  // Final hard boundary guard: whatever survived above, no `</` can reach
  // the `<style>` element. `<\/` is the same character sequence to CSS.
  css = css.replace(/<\//g, "<\\/")

  return { css: css.trim(), warnings }
}

/**
 * Returns sanitized Custom CSS (unlayered on purpose so `[data-edgeos-part]`
 * rules cleanly override built-in `:where(...)` and `@layer` styles).
 */
export function buildCustomCssStyleSheet(
  rawCss: string | undefined | null,
  enabled = true,
): string {
  if (!enabled) return ""
  const { css } = sanitizeCustomCss(rawCss)
  if (!css) return ""
  return css
}
