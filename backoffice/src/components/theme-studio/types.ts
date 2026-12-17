import {
  type StudioPreviewEventInfo as SharedStudioPreviewEventInfo,
  STUDIO_PREVIEW_PAGES,
  type StudioPreviewPage,
  type ThemeConfig,
} from "@edgeos/shared-theme"
import type { ThemeHistorySetOptions } from "./useThemeHistory"

export type ScopeKind = "tenant" | "popup" | "flow"

export interface StudioScope {
  key: string
  kind: ScopeKind
  id: string
  label: string
  parentLabel?: string
  popupSlug?: string
  flowSlug?: string
}

export type PreviewStageMode = "live" | "instant"

export type PreviewPageId = StudioPreviewPage

export const PREVIEW_PAGES = STUDIO_PREVIEW_PAGES

export const PREVIEW_PAGE_LABELS: Record<PreviewPageId, string> =
  Object.fromEntries(
    STUDIO_PREVIEW_PAGES.map((page) => [page.id, page.label]),
  ) as Record<PreviewPageId, string>

export type PreviewViewport = "desktop" | "mobile"

export type InspectorTopTab = "presets" | "quick" | "customize"

export type CustomizeSubTab =
  | "colors"
  | "typography"
  | "backgrounds"
  | "layout"
  | "shape"
  | "brand"
  | "css"

export type BackgroundSurfaceKey =
  | "portal"
  | "login"
  | "hero"
  | "checkout"
  | "thank_you"

export interface StudioPreviewEventInfo extends SharedStudioPreviewEventInfo {
  name: string
  slug?: string | null
  tenantName?: string | null
  flowName?: string | null
  flowSlug?: string | null
}

export interface StudioInspectorContext {
  /** The sparse override layer currently being edited for this scope. */
  draft: ThemeConfig
  /** Effective merged theme (inherited + draft, with presets expanded). */
  effective: ThemeConfig
  /** Inherited theme from parent scope(s), null for Organization Defaults. */
  inherited: ThemeConfig | null
  /** Update helper accepting an updater function over the sparse draft layer. */
  onChange: (
    updater: (prev: ThemeConfig) => ThemeConfig,
    options?: ThemeHistorySetOptions,
  ) => void
  /** Active scope metadata. */
  scope: StudioScope
}
