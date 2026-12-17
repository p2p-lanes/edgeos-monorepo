import type { ThemeConfig } from "@edgeos/shared-theme"
import { Info } from "lucide-react"
import { cn } from "@/lib/utils"
import type {
  PreviewPageId,
  PreviewStageMode,
  PreviewViewport,
  StudioPreviewEventInfo,
} from "../types"
import { InstantPreviewCanvas } from "./InstantPreviewCanvas"
import { LivePortalFrame } from "./LivePortalFrame"

export interface PreviewStageProps {
  stageMode: PreviewStageMode
  portalBaseUrl: string | null
  page: PreviewPageId
  onPageChange?: (page: PreviewPageId) => void
  viewport: PreviewViewport
  effectiveTheme: ThemeConfig
  eventInfo: StudioPreviewEventInfo
}

export function PreviewStage({
  stageMode,
  portalBaseUrl,
  page,
  onPageChange,
  viewport,
  effectiveTheme,
  eventInfo,
}: PreviewStageProps) {
  const showLive = stageMode === "live" && Boolean(portalBaseUrl)
  const isMobile = viewport === "mobile"

  return (
    <div
      className="@container/stage flex h-full min-h-0 min-w-0 flex-col bg-muted/35"
      style={{
        backgroundImage:
          "radial-gradient(color-mix(in oklab, var(--border) 60%, transparent) 1px, transparent 1px)",
        backgroundSize: "16px 16px",
      }}
    >
      {!portalBaseUrl && (
        <div className="flex shrink-0 items-center gap-2 border-b bg-background/85 px-3 py-1.5 text-[11px] text-muted-foreground">
          <Info className="h-3.5 w-3.5 shrink-0" />
          <span>
            Showing <strong>Instant Stage</strong> (configure{" "}
            <code className="rounded bg-muted px-1 font-mono text-[10px]">
              VITE_PORTAL_DOMAIN
            </code>{" "}
            or a custom domain to enable the live Portal iframe).
          </span>
        </div>
      )}

      <div
        className={cn(
          "flex min-h-0 flex-1 items-stretch justify-center overflow-auto",
          isMobile ? "p-3 @min-[454px]/stage:p-6" : "p-3 @lg/stage:p-4",
        )}
      >
        <div
          data-testid="preview-viewport-frame"
          data-viewport={viewport}
          className={cn(
            "flex min-h-0 flex-col overflow-hidden bg-background shadow-lg ring-1 ring-border transition-all duration-200",
            isMobile
              ? "h-full max-h-[780px] w-[calc(390px+1rem)] max-w-full rounded-[2rem] border-8 border-zinc-900/90 dark:border-zinc-700"
              : "h-full w-full rounded-xl",
          )}
        >
          {showLive && portalBaseUrl ? (
            <LivePortalFrame
              portalBaseUrl={portalBaseUrl}
              page={page}
              onPageChange={onPageChange}
              eventInfo={eventInfo}
              effectiveTheme={effectiveTheme}
            />
          ) : (
            <div className="min-h-0 flex-1 overflow-y-auto">
              <InstantPreviewCanvas
                effectiveTheme={effectiveTheme}
                page={page}
                viewport={viewport}
                eventInfo={eventInfo}
              />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
