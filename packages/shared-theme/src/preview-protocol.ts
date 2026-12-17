/**
 * Shared postMessage preview protocol between Backoffice Theme Studio and
 * Portal `/studio-preview`.
 */

export const THEME_PREVIEW_MESSAGE_TYPE = "edgeos:theme-preview"
export const THEME_PREVIEW_READY_MESSAGE_TYPE = "edgeos:theme-preview-ready"
export const STUDIO_PREVIEW_NAVIGATE_MESSAGE_TYPE =
  "edgeos:studio-preview-navigate"

export type StudioPreviewPage =
  | "home"
  | "login"
  | "application"
  | "passes"
  | "events"
  | "directory"
  | "checkout"
  | "thank-you"
  | "coming-soon"

export const STUDIO_PREVIEW_PAGES: readonly {
  id: StudioPreviewPage
  label: string
}[] = [
  { id: "home", label: "Portal Home" },
  { id: "login", label: "Login" },
  { id: "application", label: "Application Form" },
  { id: "passes", label: "Passes & Tickets" },
  { id: "events", label: "Events & Schedule" },
  { id: "directory", label: "Attendee Directory" },
  { id: "checkout", label: "Checkout" },
  { id: "thank-you", label: "Thank-You Page" },
  { id: "coming-soon", label: "Coming Soon" },
] as const

export interface StudioPreviewEventInfo {
  name?: string
  tagline?: string | null
  location?: string | null
  start_date?: string | null
  end_date?: string | null
  image_url?: string | null
  logo_url?: string | null
}

export function clampPercent(
  value: number | undefined,
  fallback: number,
  min = 0,
  max = 100,
): number {
  if (typeof value !== "number" || Number.isNaN(value)) return fallback
  return Math.max(min, Math.min(max, value))
}
