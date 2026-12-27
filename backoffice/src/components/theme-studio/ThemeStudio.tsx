import type { ThemeConfig } from "@edgeos/shared-theme"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { AlertCircle, RefreshCw } from "lucide-react"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import {
  PopupsService,
  SalesFlowsService,
  TenantsService,
  type ThemeStateResponse,
} from "@/client"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from "@/components/ui/resizable"
import { Skeleton } from "@/components/ui/skeleton"
import useCustomToast from "@/hooks/useCustomToast"
import {
  UnsavedChangesDialog,
  useDirtyBlocker,
} from "@/hooks/useUnsavedChanges"
import { getPortalBaseUrl } from "@/lib/portal-urls"
import { salesFlowsQueryKey } from "@/lib/salesFlowQueries"
import { cn } from "@/lib/utils"
import { createErrorHandler } from "@/utils"
import { InspectorRail } from "./InspectorRail"
import { PreviewStage } from "./preview/PreviewStage"
import { StudioToolbar } from "./StudioToolbar"
import {
  cleanThemeConfig,
  computeEffectiveTheme,
  hasScopeOverrides,
  isThemeEqual,
} from "./themeHelpers"
import type {
  PreviewPageId,
  PreviewStageMode,
  PreviewViewport,
  ScopeKind,
  StudioPreviewEventInfo,
  StudioScope,
} from "./types"
import { useThemeHistory, useThemeHistoryShortcuts } from "./useThemeHistory"

export function themeStateQueryKey(kind: ScopeKind, id: string) {
  return ["theme-state", kind, id] as const
}

interface ScopeApi {
  get: (id: string) => Promise<ThemeStateResponse>
  saveDraft: (
    id: string,
    themeConfig: ThemeConfig,
  ) => Promise<ThemeStateResponse>
  discardDraft: (id: string) => Promise<ThemeStateResponse>
  publish: (id: string) => Promise<ThemeStateResponse>
}

const SCOPE_API: Record<ScopeKind, ScopeApi> = {
  tenant: {
    get: (tenantId) => TenantsService.getTenantTheme({ tenantId }),
    saveDraft: (tenantId, themeConfig) =>
      TenantsService.saveTenantThemeDraft({
        tenantId,
        requestBody: { theme_config: themeConfig as Record<string, unknown> },
      }),
    discardDraft: (tenantId) =>
      TenantsService.discardTenantThemeDraft({ tenantId }),
    publish: (tenantId) => TenantsService.publishTenantTheme({ tenantId }),
  },
  popup: {
    get: (popupId) => PopupsService.getPopupTheme({ popupId }),
    saveDraft: (popupId, themeConfig) =>
      PopupsService.savePopupThemeDraft({
        popupId,
        requestBody: { theme_config: themeConfig as Record<string, unknown> },
      }),
    discardDraft: (popupId) =>
      PopupsService.discardPopupThemeDraft({ popupId }),
    publish: (popupId) => PopupsService.publishPopupTheme({ popupId }),
  },
  flow: {
    get: (flowId) => SalesFlowsService.getSalesFlowTheme({ flowId }),
    saveDraft: (flowId, themeConfig) =>
      SalesFlowsService.saveSalesFlowThemeDraft({
        flowId,
        requestBody: { theme_config: themeConfig as Record<string, unknown> },
      }),
    discardDraft: (flowId) =>
      SalesFlowsService.discardSalesFlowThemeDraft({ flowId }),
    publish: (flowId) => SalesFlowsService.publishSalesFlowTheme({ flowId }),
  },
}

type PendingSwitch =
  | { kind: "scope"; scopeKey: string }
  | { kind: "popup"; popupId: string | null | undefined; scopeKey: string }

interface ThemeScopeWorkspaceProps {
  scopes: StudioScope[]
  activeScope: StudioScope
  themeState: ThemeStateResponse
  onScopeChange: (scopeKey: string) => void
  onLocalChangesChange: (dirty: boolean) => void
  stageMode: PreviewStageMode
  onStageModeChange: (mode: PreviewStageMode) => void
  portalBaseUrl: string | null
  previewPage: PreviewPageId
  onPreviewPageChange: (page: PreviewPageId) => void
  viewport: PreviewViewport
  onViewportChange: (viewport: PreviewViewport) => void
  eventInfo: StudioPreviewEventInfo
  stacked: boolean
}

function ThemeScopeWorkspace({
  scopes,
  activeScope,
  themeState,
  onScopeChange,
  onLocalChangesChange,
  stageMode,
  onStageModeChange,
  portalBaseUrl,
  previewPage,
  onPreviewPageChange,
  viewport,
  onViewportChange,
  eventInfo,
  stacked,
}: ThemeScopeWorkspaceProps) {
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()

  const initialLayer = (themeState.draft ??
    themeState.published ??
    {}) as ThemeConfig
  const history = useThemeHistory(initialLayer)
  const [serverSnapshot, setServerSnapshot] =
    useState<ThemeConfig>(initialLayer)

  // Keyboard shortcuts: Cmd/Ctrl+Z and Cmd/Ctrl+Shift+Z
  useThemeHistoryShortcuts(history.undo, history.redo, true)

  const inheritedTheme = (themeState.inherited ?? null) as ThemeConfig | null
  const effectiveTheme = useMemo(
    () => computeEffectiveTheme(inheritedTheme, history.present),
    [inheritedTheme, history.present],
  )

  const hasLocalChanges = useMemo(
    () => !isThemeEqual(history.present, serverSnapshot),
    [history.present, serverSnapshot],
  )

  useEffect(() => {
    onLocalChangesChange(hasLocalChanges)
    return () => onLocalChangesChange(false)
  }, [hasLocalChanges, onLocalChangesChange])

  const hasServerDraft = Boolean(themeState.has_unpublished_changes)
  const hasOverrides = useMemo(
    () => hasScopeOverrides(history.present),
    [history.present],
  )

  // Block accidental route navigation when unsaved local edits exist
  const blocker = useDirtyBlocker(hasLocalChanges)

  const syncFromServerResponse = useCallback(
    (scope: StudioScope, res: ThemeStateResponse) => {
      queryClient.setQueryData(themeStateQueryKey(scope.kind, scope.id), res)
      if (scope.key !== activeScope.key) return
      const nextLayer = (res.draft ?? res.published ?? {}) as ThemeConfig
      history.reset(nextLayer)
      setServerSnapshot(nextLayer)
    },
    [queryClient, activeScope.key, history.reset],
  )

  const saveDraftMutation = useMutation({
    mutationFn: ({
      scope,
      payload,
    }: {
      scope: StudioScope
      payload: ThemeConfig
    }) => SCOPE_API[scope.kind].saveDraft(scope.id, payload),
    onSuccess: (res, { scope }) => {
      syncFromServerResponse(scope, res)
      showSuccessToast("Draft saved")
    },
    onError: createErrorHandler(showErrorToast),
  })

  const discardDraftMutation = useMutation({
    mutationFn: ({ scope }: { scope: StudioScope }) =>
      SCOPE_API[scope.kind].discardDraft(scope.id),
    onSuccess: (res, { scope }) => {
      syncFromServerResponse(scope, res)
      showSuccessToast("Draft discarded")
    },
    onError: createErrorHandler(showErrorToast),
  })

  const publishMutation = useMutation({
    mutationFn: async ({
      scope,
      payload,
    }: {
      scope: StudioScope
      payload: ThemeConfig | null
    }) => {
      if (payload !== null) {
        await SCOPE_API[scope.kind].saveDraft(scope.id, payload)
      }
      return SCOPE_API[scope.kind].publish(scope.id)
    },
    onSuccess: (res, { scope }) => {
      syncFromServerResponse(scope, res)
      queryClient.invalidateQueries({ queryKey: ["theme-state"] })
      queryClient.invalidateQueries({ queryKey: ["tenants"] })
      queryClient.invalidateQueries({ queryKey: ["popups"] })
      queryClient.invalidateQueries({ queryKey: ["sales-flows"] })
      showSuccessToast("Theme published live")
    },
    onError: createErrorHandler(showErrorToast),
  })

  const handleResetScope = useCallback(() => {
    history.set({})
  }, [history.set])

  return (
    <>
      <StudioToolbar
        scopes={scopes}
        activeScope={activeScope}
        onScopeChange={onScopeChange}
        hasOverrides={hasOverrides}
        onResetScope={handleResetScope}
        stageMode={stageMode}
        onStageModeChange={onStageModeChange}
        canUseLivePortal={Boolean(portalBaseUrl)}
        previewPage={previewPage}
        onPreviewPageChange={onPreviewPageChange}
        viewport={viewport}
        onViewportChange={onViewportChange}
        canUndo={history.canUndo}
        canRedo={history.canRedo}
        onUndo={history.undo}
        onRedo={history.redo}
        hasLocalChanges={hasLocalChanges}
        hasServerDraft={hasServerDraft}
        isSavingDraft={saveDraftMutation.isPending}
        isDiscardingDraft={discardDraftMutation.isPending}
        isPublishing={publishMutation.isPending}
        onSaveDraft={() =>
          saveDraftMutation.mutate({
            scope: activeScope,
            payload: cleanThemeConfig(history.present),
          })
        }
        onDiscardDraft={() =>
          discardDraftMutation.mutate({ scope: activeScope })
        }
        onPublish={() =>
          publishMutation.mutate({
            scope: activeScope,
            payload: hasLocalChanges ? cleanThemeConfig(history.present) : null,
          })
        }
      />

      <div className="min-h-0 min-w-0 flex-1">
        <ResizablePanelGroup orientation={stacked ? "vertical" : "horizontal"}>
          <ResizablePanel
            defaultSize={stacked ? "50%" : "38%"}
            minSize={stacked ? "40%" : "320px"}
            maxSize={stacked ? "65%" : "55%"}
          >
            <InspectorRail
              draft={history.present}
              effective={effectiveTheme}
              inherited={inheritedTheme}
              onChange={history.set}
              scope={activeScope}
            />
          </ResizablePanel>

          <ResizableHandle withHandle />

          <ResizablePanel
            defaultSize={stacked ? "50%" : "62%"}
            minSize={stacked ? "35%" : "352px"}
          >
            <PreviewStage
              stageMode={stageMode}
              portalBaseUrl={portalBaseUrl}
              page={previewPage}
              onPageChange={onPreviewPageChange}
              viewport={viewport}
              effectiveTheme={effectiveTheme}
              eventInfo={eventInfo}
            />
          </ResizablePanel>
        </ResizablePanelGroup>
      </div>

      <UnsavedChangesDialog blocker={blocker} />
    </>
  )
}

export interface ThemeStudioProps {
  tenantId: string
  popupId?: string | null
}

export function ThemeStudio({ tenantId, popupId }: ThemeStudioProps) {
  const workspaceRef = useRef<HTMLDivElement>(null)
  const [stacked, setStacked] = useState(false)

  useEffect(() => {
    const workspace = workspaceRef.current
    if (!workspace) return
    // The sidebar and docked assistant can both reduce the available width.
    const observer = new ResizeObserver(([entry]) => {
      setStacked(entry.contentRect.width < 680)
    })
    observer.observe(workspace)
    return () => observer.disconnect()
  }, [])

  const [activePopupId, setActivePopupId] = useState<string | null | undefined>(
    popupId,
  )
  const prevPropPopupIdRef = useRef<string | null | undefined>(popupId)
  const hasLocalChangesRef = useRef(false)
  const handleLocalChangesChange = useCallback((dirty: boolean) => {
    hasLocalChangesRef.current = dirty
  }, [])

  const { data: tenant } = useQuery({
    queryKey: ["tenants", tenantId],
    queryFn: () => TenantsService.getTenant({ tenantId }),
    staleTime: 5 * 60 * 1000,
  })

  const { data: popup } = useQuery({
    queryKey: ["popups", activePopupId],
    queryFn: () => PopupsService.getPopup({ popupId: activePopupId! }),
    enabled: Boolean(activePopupId),
  })

  const { data: flowsData } = useQuery({
    queryKey: activePopupId
      ? salesFlowsQueryKey(activePopupId)
      : ["sales-flows", "none"],
    queryFn: () =>
      SalesFlowsService.listSalesFlows({ popupId: activePopupId!, limit: 100 }),
    enabled: Boolean(activePopupId),
  })
  const flows = flowsData?.results ?? []

  // Build available 3-tier scopes
  const scopes = useMemo<StudioScope[]>(() => {
    const list: StudioScope[] = [
      {
        key: `tenant:${tenantId}`,
        kind: "tenant",
        id: tenantId,
        label: "Organization Defaults",
      },
    ]
    if (activePopupId) {
      const popupName = popup?.name ?? "Gathering"
      list.push({
        key: `popup:${activePopupId}`,
        kind: "popup",
        id: activePopupId,
        label: `Gathering: ${popupName}`,
        parentLabel: "Organization",
        popupSlug: popup?.slug ?? undefined,
      })
      for (const flow of flows) {
        list.push({
          key: `flow:${flow.id}`,
          kind: "flow",
          id: flow.id,
          label: `Checkout: ${flow.name}`,
          parentLabel: popupName,
          popupSlug: popup?.slug ?? undefined,
          flowSlug: flow.slug,
        })
      }
    }
    return list
  }, [tenantId, activePopupId, popup?.name, popup?.slug, flows])

  const defaultScopeKey = activePopupId
    ? `popup:${activePopupId}`
    : `tenant:${tenantId}`
  const [selectedScopeKey, setSelectedScopeKey] =
    useState<string>(defaultScopeKey)
  const [pendingSwitch, setPendingSwitch] = useState<PendingSwitch | null>(null)

  const activeScope = useMemo(
    () =>
      scopes.find((s) => s.key === selectedScopeKey) ??
      scopes.find((s) => s.key === defaultScopeKey) ??
      scopes[0],
    [scopes, selectedScopeKey, defaultScopeKey],
  )

  // Guard workspace popupId changes when unsaved local edits exist
  useEffect(() => {
    if (prevPropPopupIdRef.current === popupId) return
    prevPropPopupIdRef.current = popupId
    if (popupId === activePopupId) return

    const nextDefaultScopeKey = popupId
      ? `popup:${popupId}`
      : `tenant:${tenantId}`

    if (selectedScopeKey === `tenant:${tenantId}`) {
      setActivePopupId(popupId)
      return
    }

    if (hasLocalChangesRef.current) {
      setPendingSwitch({
        kind: "popup",
        popupId,
        scopeKey: nextDefaultScopeKey,
      })
      return
    }

    setActivePopupId(popupId)
    setSelectedScopeKey(nextDefaultScopeKey)
  }, [popupId, activePopupId, selectedScopeKey, tenantId])

  // Keep selectedScopeKey valid if a previously selected flow disappears
  useEffect(() => {
    if (!scopes.some((s) => s.key === selectedScopeKey)) {
      setSelectedScopeKey(defaultScopeKey)
    }
  }, [scopes, selectedScopeKey, defaultScopeKey])

  const portalBaseUrl = useMemo(() => getPortalBaseUrl(tenant), [tenant])
  const [pickedStageMode, setPickedStageMode] =
    useState<PreviewStageMode | null>(null)
  const stageMode: PreviewStageMode = portalBaseUrl
    ? (pickedStageMode ?? "live")
    : "instant"

  const [previewPage, setPreviewPage] = useState<PreviewPageId>("home")
  const [viewport, setViewport] = useState<PreviewViewport>("desktop")

  // Fetch ThemeStateResponse for the active scope
  const {
    data: themeState,
    isError: isThemeError,
    refetch: refetchThemeState,
  } = useQuery({
    queryKey: themeStateQueryKey(activeScope.kind, activeScope.id),
    queryFn: () => SCOPE_API[activeScope.kind].get(activeScope.id),
  })

  const commitScopeSwitch = useCallback((nextKey: string) => {
    setSelectedScopeKey(nextKey)
    setPendingSwitch(null)
    if (nextKey.startsWith("flow:")) {
      setPreviewPage((current) =>
        current === "home" || current === "login" ? "checkout" : current,
      )
    }
  }, [])

  const handleScopeChange = useCallback(
    (nextKey: string) => {
      if (nextKey === activeScope.key) return
      if (hasLocalChangesRef.current) {
        setPendingSwitch({ kind: "scope", scopeKey: nextKey })
        return
      }
      commitScopeSwitch(nextKey)
    },
    [activeScope.key, commitScopeSwitch],
  )

  const confirmPendingSwitch = useCallback(() => {
    if (!pendingSwitch) return
    if (pendingSwitch.kind === "popup") {
      setActivePopupId(pendingSwitch.popupId)
    }
    commitScopeSwitch(pendingSwitch.scopeKey)
  }, [pendingSwitch, commitScopeSwitch])

  const activeFlow =
    activeScope.kind === "flow"
      ? flows.find((f) => f.id === activeScope.id)
      : flows[0]

  const eventInfo = useMemo<StudioPreviewEventInfo>(
    () => ({
      name: popup?.name ?? tenant?.name ?? "EdgeOS Portal",
      tagline: popup?.tagline ?? null,
      location: popup?.location ?? null,
      start_date: popup?.start_date ?? null,
      end_date: popup?.end_date ?? null,
      slug: popup?.slug ?? null,
      tenantName: tenant?.name ?? null,
      flowName: activeFlow?.name ?? null,
      flowSlug: activeFlow?.slug ?? null,
      image_url: popup?.image_url ?? null,
      logo_url: tenant?.logo_url ?? null,
    }),
    [popup, tenant, activeFlow],
  )

  return (
    <div
      ref={workspaceRef}
      className={cn(
        "@container/studio flex h-[calc(100dvh-4rem)] min-w-0 flex-col overflow-hidden bg-background",
        stacked ? "min-h-[840px]" : "min-h-[560px]",
      )}
    >
      {!isThemeError && themeState !== undefined ? (
        <ThemeScopeWorkspace
          key={activeScope.key}
          scopes={scopes}
          activeScope={activeScope}
          themeState={themeState}
          onScopeChange={handleScopeChange}
          onLocalChangesChange={handleLocalChangesChange}
          stageMode={stageMode}
          onStageModeChange={setPickedStageMode}
          portalBaseUrl={portalBaseUrl}
          previewPage={previewPage}
          onPreviewPageChange={setPreviewPage}
          viewport={viewport}
          onViewportChange={setViewport}
          eventInfo={eventInfo}
          stacked={stacked}
        />
      ) : (
        <>
          <StudioToolbar
            scopes={scopes}
            activeScope={activeScope}
            onScopeChange={handleScopeChange}
            hasOverrides={false}
            onResetScope={() => {}}
            stageMode={stageMode}
            onStageModeChange={setPickedStageMode}
            canUseLivePortal={Boolean(portalBaseUrl)}
            previewPage={previewPage}
            onPreviewPageChange={setPreviewPage}
            viewport={viewport}
            onViewportChange={setViewport}
            canUndo={false}
            canRedo={false}
            onUndo={() => {}}
            onRedo={() => {}}
            hasLocalChanges={false}
            hasServerDraft={false}
            isSavingDraft={false}
            isDiscardingDraft={false}
            isPublishing={false}
            onSaveDraft={() => {}}
            onDiscardDraft={() => {}}
            onPublish={() => {}}
          />

          <div className="min-h-0 min-w-0 flex-1">
            {isThemeError ? (
              <div
                role="alert"
                className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center"
              >
                <AlertCircle className="h-8 w-8 text-destructive" />
                <div className="space-y-1">
                  <p className="text-sm font-medium text-foreground">
                    Could not load theme for {activeScope.label}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    Check your connection or try reloading this scope.
                  </p>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="gap-1.5"
                  onClick={() => refetchThemeState()}
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Retry
                </Button>
              </div>
            ) : (
              <div className="grid h-full grid-cols-12 gap-4 p-4">
                <Skeleton className="col-span-5 h-full rounded-lg" />
                <Skeleton className="col-span-7 h-full rounded-lg" />
              </div>
            )}
          </div>
        </>
      )}

      {/* Confirm switching scope or gathering when unsaved local edits exist */}
      <Dialog
        open={Boolean(pendingSwitch)}
        onOpenChange={(open) => {
          if (!open) setPendingSwitch(null)
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Unsaved theme edits</DialogTitle>
            <DialogDescription>
              You have unsaved edits on{" "}
              <strong className="wrap-anywhere font-medium text-foreground">
                {activeScope.label}
              </strong>
              . Switch scopes and discard them, or stay to save your draft
              first?
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setPendingSwitch(null)}
            >
              Stay here
            </Button>
            <Button
              type="button"
              variant="destructive"
              onClick={confirmPendingSwitch}
            >
              Discard & switch
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
