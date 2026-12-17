/**
 * Live theme preview channel for the backoffice Theme Studio.
 *
 * The studio embeds the portal in an iframe (or opens it with
 * `?studio_preview=1`) and posts `{ type: "edgeos:theme-preview", theme }`
 * on every edit, so the portal restyles instantly without a save + reload.
 * The dedicated multi-screen route (`/studio-preview`) also reads optional
 * `page` and `eventInfo` fields to switch screens without reloading; older
 * studios that only send `theme` keep working unchanged.
 *
 * The preview only ever changes how this browser tab looks — it is never
 * persisted — but it can change on-screen copy (login headline), so a page
 * framed by a stranger must not accept it. Messages are honoured only when:
 *   - the page is in preview mode (framed, or `?studio_preview=1`),
 *   - they come from the embedding window (or the opener), and
 *   - their origin is an allowed backoffice origin
 *     (`NEXT_PUBLIC_BACKOFFICE_URL`, comma-separated; localhost in dev).
 */

import {
  STUDIO_PREVIEW_NAVIGATE_MESSAGE_TYPE,
  STUDIO_PREVIEW_PAGES,
  type StudioPreviewEventInfo,
  type StudioPreviewPage,
  THEME_PREVIEW_MESSAGE_TYPE,
  THEME_PREVIEW_READY_MESSAGE_TYPE,
  type ThemeConfig,
} from "@edgeos/shared-theme"

export interface ThemePreviewMessage {
  type: typeof THEME_PREVIEW_MESSAGE_TYPE
  /** The theme being edited; `null` clears the preview. */
  theme: ThemeConfig | null
  /** Screen to show in `/studio-preview`; omitted keeps the current one. */
  page?: StudioPreviewPage
  /** Sample gathering copy for `/studio-preview`; omitted keeps the current
   *  one, `null` clears it. */
  eventInfo?: StudioPreviewEventInfo | null
}

export function isStudioPreviewPage(
  value: unknown,
): value is StudioPreviewPage {
  return (
    typeof value === "string" &&
    STUDIO_PREVIEW_PAGES.some((page) => page.id === value)
  )
}

const EVENT_INFO_KEYS = [
  "name",
  "tagline",
  "location",
  "start_date",
  "end_date",
  "image_url",
  "logo_url",
] as const satisfies readonly (keyof StudioPreviewEventInfo)[]

/** Keeps only the known keys, with string (or null) values. */
function parseEventInfo(
  value: unknown,
): StudioPreviewEventInfo | null | undefined {
  if (value === null) return null
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return undefined
  }
  const source = value as Record<string, unknown>
  const info: Record<string, string | null> = {}
  for (const key of EVENT_INFO_KEYS) {
    const field = source[key]
    if (typeof field === "string") info[key] = field
    else if (field === null && key !== "name") info[key] = null
  }
  return info as StudioPreviewEventInfo
}

export function parseThemePreviewMessage(
  data: unknown,
): ThemePreviewMessage | null {
  if (!data || typeof data !== "object") return null
  const message = data as Partial<ThemePreviewMessage>
  if (message.type !== THEME_PREVIEW_MESSAGE_TYPE) return null
  const theme = message.theme
  let parsed: ThemePreviewMessage
  if (theme === null) {
    parsed = { type: THEME_PREVIEW_MESSAGE_TYPE, theme: null }
  } else if (!theme || typeof theme !== "object" || Array.isArray(theme)) {
    return null
  } else {
    parsed = { type: THEME_PREVIEW_MESSAGE_TYPE, theme }
  }
  if (isStudioPreviewPage(message.page)) parsed.page = message.page
  const eventInfo = parseEventInfo(message.eventInfo)
  if (eventInfo !== undefined) parsed.eventInfo = eventInfo
  return parsed
}

function originOf(value: string): string | null {
  try {
    return new URL(value).origin
  } catch {
    return null
  }
}

/**
 * `<meta>` the root layout renders with the runtime `BACKOFFICE_URL`
 * (comma-separated), so deployments allow their backoffice without baking
 * the URL into the client bundle at build time.
 */
export const PREVIEW_ORIGINS_META_NAME = "edgeos-preview-origins"

function runtimePreviewOrigins(): string {
  if (typeof document === "undefined") return ""
  return (
    document
      .querySelector<HTMLMetaElement>(
        `meta[name="${PREVIEW_ORIGINS_META_NAME}"]`,
      )
      ?.getAttribute("content") ?? ""
  )
}

export function getAllowedPreviewOrigins(): string[] {
  const configured = [
    process.env.NEXT_PUBLIC_BACKOFFICE_URL ?? "",
    runtimePreviewOrigins(),
  ]
    .join(",")
    .split(",")
    .map((value) => originOf(value.trim()))
    .filter((origin): origin is string => Boolean(origin))
  return Array.from(new Set(configured))
}

function isDevLocalOrigin(origin: string): boolean {
  if (process.env.NODE_ENV === "production") return false
  try {
    const { hostname } = new URL(origin)
    return (
      hostname === "localhost" ||
      hostname.endsWith(".localhost") ||
      hostname === "127.0.0.1"
    )
  } catch {
    return false
  }
}

export function isAllowedPreviewOrigin(origin: string): boolean {
  return getAllowedPreviewOrigins().includes(origin) || isDevLocalOrigin(origin)
}

/** Path of the dedicated multi-screen preview route. */
export const STUDIO_PREVIEW_PATH = "/studio-preview"

export function isThemePreviewMode(win: Window = window): boolean {
  try {
    if (
      new URLSearchParams(win.location.search).get("studio_preview") === "1" ||
      win.location.pathname === STUDIO_PREVIEW_PATH ||
      win.location.pathname.startsWith(`${STUDIO_PREVIEW_PATH}/`)
    ) {
      return true
    }
  } catch {
    // ignore malformed locations
  }
  return win.parent !== win
}

/** Tells the embedding studio which screen the preview switched to. */
export function postStudioPreviewNavigate(
  page: StudioPreviewPage,
  win: Window = window,
): void {
  const target = win.parent !== win ? win.parent : win.opener
  // A screen name is not sensitive, so any embedder may hear it; the studio
  // checks the sender before acting on it.
  target?.postMessage({ type: STUDIO_PREVIEW_NAVIGATE_MESSAGE_TYPE, page }, "*")
}

// ─── Store shared by every ThemeProvider on the page ────────────────────────

export interface ThemePreviewState {
  theme: ThemeConfig | null
  /** Last screen the studio asked for; `null` until it asks. */
  page: StudioPreviewPage | null
  eventInfo: StudioPreviewEventInfo | null
}

const INITIAL_STATE: ThemePreviewState = Object.freeze({
  theme: null,
  page: null,
  eventInfo: null,
})

// Replaced (never mutated) on every message, so it doubles as a stable
// `useSyncExternalStore` snapshot.
let previewState: ThemePreviewState = INITIAL_STATE
const subscribers = new Set<() => void>()
let detach: (() => void) | null = null

function emit() {
  for (const callback of subscribers) callback()
}

function handleMessage(event: MessageEvent) {
  const fromEmbedder =
    (window.parent !== window && event.source === window.parent) ||
    (window.opener != null && event.source === window.opener)
  if (!fromEmbedder) return
  if (!isAllowedPreviewOrigin(event.origin)) return
  const message = parseThemePreviewMessage(event.data)
  if (!message) return
  previewState = {
    theme: message.theme,
    page: message.page ?? previewState.page,
    eventInfo:
      message.eventInfo !== undefined
        ? message.eventInfo
        : previewState.eventInfo,
  }
  emit()
}

function attach() {
  if (detach || typeof window === "undefined") return
  if (!isThemePreviewMode()) return
  window.addEventListener("message", handleMessage)
  detach = () => window.removeEventListener("message", handleMessage)
  // Tell the studio it can start pushing. A constant, so broadcasting it
  // leaks nothing; the theme itself only flows in from allowed origins.
  const target = window.parent !== window ? window.parent : window.opener
  target?.postMessage({ type: THEME_PREVIEW_READY_MESSAGE_TYPE }, "*")
}

export function subscribeThemePreview(callback: () => void): () => void {
  subscribers.add(callback)
  attach()
  return () => {
    subscribers.delete(callback)
    if (subscribers.size === 0 && detach) {
      detach()
      detach = null
      previewState = INITIAL_STATE
    }
  }
}

export function getThemePreviewSnapshot(): ThemeConfig | null {
  return previewState.theme
}

export function getThemePreviewServerSnapshot(): ThemeConfig | null {
  return null
}

/** Same store as `subscribeThemePreview`, for readers of the full state. */
export const subscribeThemePreviewState = subscribeThemePreview

/** Theme, requested screen and sample gathering copy from the studio. */
export function getThemePreviewStateSnapshot(): ThemePreviewState {
  return previewState
}

export function getThemePreviewStateServerSnapshot(): ThemePreviewState {
  return INITIAL_STATE
}
