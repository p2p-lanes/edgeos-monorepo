import {
  Building2,
  Calendar,
  Globe,
  Layers,
  Monitor,
  Redo2,
  RotateCcw,
  Save,
  Send,
  ShoppingCart,
  Smartphone,
  Sparkles,
  Trash2,
  Undo2,
} from "lucide-react"
import { useState } from "react"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button, buttonVariants } from "@/components/ui/button"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"
import {
  PREVIEW_PAGES,
  type PreviewPageId,
  type PreviewStageMode,
  type PreviewViewport,
  type StudioScope,
} from "./types"

export interface StudioToolbarProps {
  scopes: StudioScope[]
  activeScope: StudioScope
  onScopeChange: (scopeKey: string) => void
  hasOverrides: boolean
  onResetScope: () => void
  stageMode: PreviewStageMode
  onStageModeChange: (mode: PreviewStageMode) => void
  canUseLivePortal: boolean
  previewPage: PreviewPageId
  onPreviewPageChange: (page: PreviewPageId) => void
  viewport: PreviewViewport
  onViewportChange: (viewport: PreviewViewport) => void
  canUndo: boolean
  canRedo: boolean
  onUndo: () => void
  onRedo: () => void
  hasLocalChanges: boolean
  hasServerDraft: boolean
  isSavingDraft: boolean
  isDiscardingDraft: boolean
  isPublishing: boolean
  onSaveDraft: () => void
  onDiscardDraft: () => void
  onPublish: () => void
}

function ScopeIcon({ kind }: { kind: StudioScope["kind"] }) {
  switch (kind) {
    case "tenant":
      return (
        <Building2 className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
      )
    case "popup":
      return <Calendar className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
    case "flow":
      return (
        <ShoppingCart className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
      )
  }
}

export function StudioToolbar({
  scopes,
  activeScope,
  onScopeChange,
  hasOverrides,
  onResetScope,
  stageMode,
  onStageModeChange,
  canUseLivePortal,
  previewPage,
  onPreviewPageChange,
  viewport,
  onViewportChange,
  canUndo,
  canRedo,
  onUndo,
  onRedo,
  hasLocalChanges,
  hasServerDraft,
  isSavingDraft,
  isDiscardingDraft,
  isPublishing,
  onSaveDraft,
  onDiscardDraft,
  onPublish,
}: StudioToolbarProps) {
  const [discardDialogOpen, setDiscardDialogOpen] = useState(false)
  const isBusy = isSavingDraft || isDiscardingDraft || isPublishing
  const hasAnyUnpublished = hasLocalChanges || hasServerDraft

  return (
    <div className="relative z-10 flex min-h-13 min-w-0 shrink-0 flex-wrap items-center gap-2 border-b bg-background/95 px-3 py-2 backdrop-blur supports-[backdrop-filter]:bg-background/80">
      {/* Scope Switcher + Inheritance Pill */}
      <div className="flex min-w-0 max-w-full flex-wrap items-center gap-1.5">
        <Select
          value={activeScope.key}
          onValueChange={onScopeChange}
          disabled={isBusy}
        >
          <SelectTrigger
            size="sm"
            aria-label="Theme scope"
            title={activeScope.label}
            className="h-8 w-64 max-w-full shrink-0 bg-background text-xs font-medium *:data-[slot=select-value]:min-w-0"
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent className="max-w-[min(28rem,95vw)]">
            {scopes.map((scope) => (
              <SelectItem key={scope.key} value={scope.key}>
                <span className="flex min-w-0 items-center gap-1.5">
                  <ScopeIcon kind={scope.kind} />
                  <span className="wrap-anywhere [[data-slot=select-trigger]_&]:truncate">
                    {scope.label}
                  </span>
                </span>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        {activeScope.parentLabel && (
          <div className="flex min-w-0 items-center gap-1">
            <Badge
              variant={hasOverrides ? "secondary" : "outline"}
              title={hasOverrides ? undefined : activeScope.parentLabel}
              className="hidden h-6 max-w-52 gap-1 px-2 text-[11px] font-normal @min-[1024px]/studio:inline-flex"
            >
              <Layers className="h-3 w-3 shrink-0" />
              <span className="truncate">
                {hasOverrides
                  ? "Overrides active"
                  : `Inherits from ${activeScope.parentLabel}`}
              </span>
            </Badge>
            {hasOverrides && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-6 w-6 text-muted-foreground hover:text-foreground"
                    disabled={isBusy}
                    onClick={onResetScope}
                    aria-label="Reset scope overrides"
                  >
                    <RotateCcw className="h-3 w-3" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent>
                  Reset all overrides to inherit from {activeScope.parentLabel}
                </TooltipContent>
              </Tooltip>
            )}
          </div>
        )}
      </div>

      <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
        {/* Stage Mode: Live Portal vs Instant Stage */}
        <fieldset
          className="inline-flex h-8 shrink-0 items-center rounded-md border bg-muted/40 p-0.5"
          aria-label="Preview stage mode"
        >
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                title="Live Portal"
                disabled={!canUseLivePortal}
                onClick={() => onStageModeChange("live")}
                aria-pressed={stageMode === "live"}
                className={cn(
                  "inline-flex h-7 items-center gap-1.5 rounded-sm px-2 text-xs font-medium transition-colors",
                  stageMode === "live"
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                  !canUseLivePortal && "cursor-not-allowed opacity-45",
                )}
              >
                <Globe className="h-3.5 w-3.5" />
                <span className="sr-only @min-[900px]/studio:not-sr-only">
                  Live Portal
                </span>
              </button>
            </TooltipTrigger>
            {!canUseLivePortal && (
              <TooltipContent>
                Set VITE_PORTAL_DOMAIN or activate a custom domain to preview
                the live Portal iframe.
              </TooltipContent>
            )}
          </Tooltip>
          <button
            type="button"
            title="Instant Stage"
            onClick={() => onStageModeChange("instant")}
            aria-pressed={stageMode === "instant"}
            className={cn(
              "inline-flex h-7 items-center gap-1.5 rounded-sm px-2 text-xs font-medium transition-colors",
              stageMode === "instant"
                ? "bg-background text-foreground shadow-xs"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            <Sparkles className="h-3.5 w-3.5" />
            <span className="sr-only @min-[900px]/studio:not-sr-only">
              Instant Stage
            </span>
          </button>
        </fieldset>

        {/* Preview Page Selector */}
        <Select
          value={previewPage}
          onValueChange={(v) => onPreviewPageChange(v as PreviewPageId)}
        >
          <SelectTrigger
            size="sm"
            aria-label="Preview page"
            className="h-8 w-44 shrink-0 bg-background text-xs"
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {PREVIEW_PAGES.map((page) => (
              <SelectItem key={page.id} value={page.id}>
                {page.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        {/* Viewport Toggle */}
        <fieldset
          className="inline-flex h-8 shrink-0 items-center rounded-md border bg-muted/40 p-0.5"
          aria-label="Preview viewport"
        >
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={() => onViewportChange("desktop")}
                aria-label="Desktop viewport"
                aria-pressed={viewport === "desktop"}
                className={cn(
                  "inline-flex h-7 w-7 items-center justify-center rounded-sm transition-colors",
                  viewport === "desktop"
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                <Monitor className="h-3.5 w-3.5" />
              </button>
            </TooltipTrigger>
            <TooltipContent>Desktop</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={() => onViewportChange("mobile")}
                aria-label="Mobile viewport"
                aria-pressed={viewport === "mobile"}
                className={cn(
                  "inline-flex h-7 w-7 items-center justify-center rounded-sm transition-colors",
                  viewport === "mobile"
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                <Smartphone className="h-3.5 w-3.5" />
              </button>
            </TooltipTrigger>
            <TooltipContent>Mobile (390px)</TooltipContent>
          </Tooltip>
        </fieldset>

        {/* Undo / Redo */}
        <div className="flex shrink-0 items-center gap-0.5">
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="h-8 w-8"
                disabled={!canUndo || isBusy}
                onClick={onUndo}
                aria-label="Undo"
              >
                <Undo2 className="h-3.5 w-3.5" />
              </Button>
            </TooltipTrigger>
            <TooltipContent>Undo (⌘Z)</TooltipContent>
          </Tooltip>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="h-8 w-8"
                disabled={!canRedo || isBusy}
                onClick={onRedo}
                aria-label="Redo"
              >
                <Redo2 className="h-3.5 w-3.5" />
              </Button>
            </TooltipTrigger>
            <TooltipContent>Redo (⌘⇧Z)</TooltipContent>
          </Tooltip>
        </div>
      </div>
      {/* Status and draft actions */}
      <div className="ml-auto flex max-w-full flex-wrap items-center justify-end gap-2">
        <span
          data-testid="theme-status-pill"
          className={cn(
            "inline-flex h-6 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 text-[11px] font-medium",
            hasLocalChanges
              ? "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300"
              : hasServerDraft
                ? "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300"
                : "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
          )}
        >
          <span
            className={cn(
              "h-1.5 w-1.5 rounded-full",
              hasAnyUnpublished ? "bg-amber-500" : "bg-emerald-500",
            )}
          />
          {hasLocalChanges
            ? "Unsaved edits"
            : hasServerDraft
              ? "Unpublished draft"
              : "Published"}
        </span>

        {hasServerDraft && (
          <>
            <LoadingButton
              type="button"
              variant="ghost"
              size="sm"
              className="h-8 gap-1.5 px-2.5 text-xs text-muted-foreground hover:text-destructive"
              loading={isDiscardingDraft}
              disabled={isBusy}
              onClick={() => setDiscardDialogOpen(true)}
            >
              <Trash2 className="h-3.5 w-3.5" />
              Discard Draft
            </LoadingButton>

            <AlertDialog
              open={discardDialogOpen}
              onOpenChange={setDiscardDialogOpen}
            >
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>
                    Discard unpublished draft?
                  </AlertDialogTitle>
                  <AlertDialogDescription>
                    This will permanently discard the saved draft for{" "}
                    <strong className="wrap-anywhere font-medium text-foreground">
                      {activeScope.label}
                    </strong>{" "}
                    and revert to the currently published theme.
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>Keep draft</AlertDialogCancel>
                  <AlertDialogAction
                    className={buttonVariants({ variant: "destructive" })}
                    onClick={() => onDiscardDraft()}
                  >
                    Discard draft
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </>
        )}

        <LoadingButton
          type="button"
          variant="outline"
          size="sm"
          className="h-8 gap-1.5 px-2.5 text-xs"
          loading={isSavingDraft}
          disabled={isBusy || !hasLocalChanges}
          onClick={onSaveDraft}
        >
          <Save className="h-3.5 w-3.5" />
          Save Draft
        </LoadingButton>

        <LoadingButton
          type="button"
          size="sm"
          className="h-8 gap-1.5 px-3 text-xs"
          loading={isPublishing}
          disabled={isBusy || !hasAnyUnpublished}
          onClick={onPublish}
        >
          <Send className="h-3.5 w-3.5" />
          Publish Live
        </LoadingButton>
      </div>
    </div>
  )
}
