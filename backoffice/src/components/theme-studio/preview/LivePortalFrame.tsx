import {
  STUDIO_PREVIEW_NAVIGATE_MESSAGE_TYPE,
  STUDIO_PREVIEW_PAGES,
  THEME_PREVIEW_MESSAGE_TYPE,
  THEME_PREVIEW_READY_MESSAGE_TYPE,
  type ThemeConfig,
} from "@edgeos/shared-theme"
import { ExternalLink, RefreshCw } from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import {
  PREVIEW_PAGE_LABELS,
  type PreviewPageId,
  type StudioPreviewEventInfo,
} from "../types"

const VALID_PREVIEW_PAGES = new Set<string>(
  STUDIO_PREVIEW_PAGES.map((page) => page.id),
)

export function buildStudioPreviewIframeUrl(portalBaseUrl: string): string {
  const base = portalBaseUrl.replace(/\/$/, "")
  return `${base}/studio-preview?studio_preview=1`
}

export function buildLivePortalPreviewUrl(
  portalBaseUrl: string,
  page: PreviewPageId,
  eventInfo: StudioPreviewEventInfo,
): string {
  const base = portalBaseUrl.replace(/\/$/, "")
  switch (page) {
    case "login":
      return `${base}/auth?studio_preview=1`
    case "coming-soon":
      return `${base}/coming-soon?studio_preview=1`
    case "checkout": {
      if (eventInfo.slug && eventInfo.flowSlug) {
        return `${base}/checkout/${eventInfo.slug}/${eventInfo.flowSlug}?studio_preview=1`
      }
      if (eventInfo.slug) {
        return `${base}/checkout/${eventInfo.slug}?studio_preview=1`
      }
      return `${base}/?studio_preview=1`
    }
    case "thank-you": {
      if (eventInfo.slug) {
        return `${base}/checkout/${eventInfo.slug}/thank-you?studio_preview=1`
      }
      return `${base}/checkout/success?studio_preview=1`
    }
    case "application":
      return eventInfo.slug
        ? `${base}/portal/${eventInfo.slug}/application?studio_preview=1`
        : `${base}/?studio_preview=1`
    case "passes":
      return eventInfo.slug
        ? `${base}/portal/${eventInfo.slug}/passes?studio_preview=1`
        : `${base}/?studio_preview=1`
    case "events":
      return eventInfo.slug
        ? `${base}/portal/${eventInfo.slug}/events?studio_preview=1`
        : `${base}/?studio_preview=1`
    case "directory":
      return eventInfo.slug
        ? `${base}/portal/${eventInfo.slug}/attendees?studio_preview=1`
        : `${base}/?studio_preview=1`
    case "home":
      if (eventInfo.slug) {
        return `${base}/portal/${eventInfo.slug}?studio_preview=1`
      }
      return `${base}/?studio_preview=1`
  }
}

export function LivePortalFrame({
  portalBaseUrl,
  page,
  onPageChange,
  eventInfo,
  effectiveTheme,
}: {
  portalBaseUrl: string
  page: PreviewPageId
  onPageChange?: (page: PreviewPageId) => void
  eventInfo: StudioPreviewEventInfo
  effectiveTheme: ThemeConfig
}) {
  const iframeRef = useRef<HTMLIFrameElement>(null)
  const onPageChangeRef = useRef(onPageChange)
  onPageChangeRef.current = onPageChange

  const latestPayloadRef = useRef<{
    theme: ThemeConfig
    page: PreviewPageId
    eventInfo: StudioPreviewEventInfo
  }>({ theme: effectiveTheme, page, eventInfo })
  latestPayloadRef.current = { theme: effectiveTheme, page, eventInfo }

  const [reloadNonce, setReloadNonce] = useState(0)
  const [isReady, setIsReady] = useState(false)

  // Stable studio-preview URL: switching pages pushes via postMessage with zero iframe reloads
  const iframeSrc = useMemo(
    () => buildStudioPreviewIframeUrl(portalBaseUrl),
    [portalBaseUrl],
  )

  const externalUrl = useMemo(
    () => buildLivePortalPreviewUrl(portalBaseUrl, page, eventInfo),
    [portalBaseUrl, page, eventInfo],
  )

  const hostLabel = useMemo(() => {
    try {
      return new URL(portalBaseUrl).host
    } catch {
      return portalBaseUrl
    }
  }, [portalBaseUrl])

  const targetOrigin = useMemo(() => {
    try {
      return new URL(portalBaseUrl).origin
    } catch {
      return null
    }
  }, [portalBaseUrl])

  const pushPreviewState = useCallback(
    (payload: {
      theme: ThemeConfig
      page: PreviewPageId
      eventInfo: StudioPreviewEventInfo
    }) => {
      const win = iframeRef.current?.contentWindow
      if (!win || !targetOrigin) return
      try {
        win.postMessage(
          {
            type: THEME_PREVIEW_MESSAGE_TYPE,
            theme: payload.theme,
            page: payload.page,
            eventInfo: payload.eventInfo,
          },
          targetOrigin,
        )
      } catch {
        // Ignore cross-origin timing errors while frame navigates
      }
    },
    [targetOrigin],
  )

  // Listen for Portal's ready handshake and internal preview navigation events
  useEffect(() => {
    if (!targetOrigin) return
    const handleMessage = (event: MessageEvent) => {
      if (event.origin !== targetOrigin) return
      const iframeWindow = iframeRef.current?.contentWindow
      if (!iframeWindow || event.source !== iframeWindow) return
      if (!event.data || typeof event.data !== "object") return

      const data = event.data as { type?: unknown; page?: unknown }
      if (data.type === THEME_PREVIEW_READY_MESSAGE_TYPE) {
        setIsReady(true)
        pushPreviewState(latestPayloadRef.current)
      } else if (
        data.type === STUDIO_PREVIEW_NAVIGATE_MESSAGE_TYPE &&
        typeof data.page === "string" &&
        VALID_PREVIEW_PAGES.has(data.page)
      ) {
        onPageChangeRef.current?.(data.page as PreviewPageId)
      }
    }
    window.addEventListener("message", handleMessage)
    return () => window.removeEventListener("message", handleMessage)
  }, [targetOrigin, pushPreviewState])

  // Reset ready flag on iframeSrc or reloadNonce changes
  // biome-ignore lint/correctness/useExhaustiveDependencies: reset handshake status when frame reloads or navigates
  useEffect(() => {
    setIsReady(false)
  }, [iframeSrc, reloadNonce])

  // Push live theme, page, and eventInfo changes at up to 60fps via rAF coalescing
  useEffect(() => {
    const rafId = window.requestAnimationFrame(() => {
      pushPreviewState({ theme: effectiveTheme, page, eventInfo })
    })
    return () => window.cancelAnimationFrame(rafId)
  }, [effectiveTheme, page, eventInfo, pushPreviewState])

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-background">
      {/* Mini browser chrome */}
      <div className="flex h-9 shrink-0 items-center justify-between gap-2 border-b bg-muted/40 px-3">
        <div className="flex min-w-0 items-center gap-2">
          <span
            className={`h-2 w-2 shrink-0 rounded-full ${
              isReady ? "bg-emerald-500" : "bg-amber-400"
            }`}
            title={
              isReady
                ? "Live preview channel connected"
                : "Waiting for portal preview handshake"
            }
          />
          <span
            data-testid="live-preview-address"
            className="truncate font-mono text-[11px] text-muted-foreground"
            title={externalUrl}
          >
            {hostLabel} · {PREVIEW_PAGE_LABELS[page]}
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="h-6 w-6"
                onClick={() => setReloadNonce((n) => n + 1)}
                aria-label="Reload preview iframe"
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </Button>
            </TooltipTrigger>
            <TooltipContent>Reload Portal frame</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="h-6 w-6"
                asChild
              >
                <a
                  href={externalUrl}
                  target="_blank"
                  rel="noreferrer"
                  aria-label="Open live portal in new tab"
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              </Button>
            </TooltipTrigger>
            <TooltipContent>Open live portal in new tab</TooltipContent>
          </Tooltip>
        </div>
      </div>

      <iframe
        key={`${iframeSrc}#${reloadNonce}`}
        ref={iframeRef}
        src={iframeSrc}
        title="Live Portal Preview"
        className="min-h-0 w-full flex-1 border-0 bg-background"
      />
    </div>
  )
}
