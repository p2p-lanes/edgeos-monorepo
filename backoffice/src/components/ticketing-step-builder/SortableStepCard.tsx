import { useSortable } from "@dnd-kit/sortable"
import { CSS } from "@dnd-kit/utilities"
import {
  getRegistryIcon,
  type LucideLikeIcon,
  resolveStepIcon,
} from "@edgeos/shared-form-ui"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { GripVertical, Lock, Pencil } from "lucide-react"
import { useRef, useState } from "react"

import { type TicketingStepPublic, TicketingStepsService } from "@/client"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import useCustomToast from "@/hooks/useCustomToast"
import { cn } from "@/lib/utils"
import { createErrorHandler } from "@/utils"
import { TEMPLATE_DEFINITIONS } from "./constants"
import { isConfirmStep } from "./stepOrder"

/** Accessible name of the lock shown instead of a drag handle on confirm. */
export const CONFIRM_PINNED_LABEL = "Always last"

interface SortableStepCardProps {
  step: TicketingStepPublic
  onEdit: (step: TicketingStepPublic) => void
  selected?: boolean
}

export type StepCardIconResolution =
  | { kind: "registry"; Icon: LucideLikeIcon }
  | { kind: "literal"; emoji: string }
  | { kind: "default"; Icon: LucideLikeIcon }

/**
 * Two ways an operator can specify the nav icon: a slug into the curated
 * Lucide registry, or a literal emoji character. If neither is set, fall
 * back to the step-type/template default. Mirrors the checkout nav
 * (`ScrollySectionNav`) and the picker's own trigger (`StepIconPicker`), so
 * the canvas, the picker, and the live checkout all agree on what renders.
 */
export function resolveStepCardIcon(
  step: Pick<TicketingStepPublic, "step_type" | "template" | "emoji">,
): StepCardIconResolution {
  const emoji = step.emoji?.trim() || null
  const RegistryIcon = getRegistryIcon(emoji)
  if (RegistryIcon) return { kind: "registry", Icon: RegistryIcon }
  if (emoji) return { kind: "literal", emoji }
  return {
    kind: "default",
    Icon: resolveStepIcon({
      stepType: step.step_type,
      template: step.template,
    }),
  }
}

export function SortableStepCard({
  step,
  onEdit,
  selected,
}: SortableStepCardProps) {
  const queryClient = useQueryClient()
  const { showErrorToast } = useCustomToast()

  const [isEditingTitle, setIsEditingTitle] = useState(false)
  const [titleDraft, setTitleDraft] = useState(step.title)
  const inputRef = useRef<HTMLInputElement>(null)
  const pinnedLast = isConfirmStep(step)

  const {
    attributes,
    listeners,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({
    id: step.id,
    // Review & Confirm is always the last step: it can't be dragged, and
    // nothing can be dropped on it, so a step dragged to the bottom lands
    // right before it.
    disabled: pinnedLast,
  })

  const style = {
    transform: CSS.Transform.toString(transform),
    transition,
    opacity: isDragging ? 0.5 : 1,
  }

  const updateMutation = useMutation({
    mutationFn: (data: { title?: string; is_enabled?: boolean }) =>
      TicketingStepsService.updateTicketingStep({
        stepId: step.id,
        requestBody: data,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["ticketing-steps"] })
    },
    onError: createErrorHandler(showErrorToast),
  })

  const templateDef = TEMPLATE_DEFINITIONS.find((v) => v.key === step.template)
  const iconResolution = resolveStepCardIcon(step)

  const handleTitleClick = () => {
    setTitleDraft(step.title)
    setIsEditingTitle(true)
    setTimeout(() => inputRef.current?.select(), 0)
  }

  const handleTitleBlur = () => {
    setIsEditingTitle(false)
    const trimmed = titleDraft.trim()
    if (trimmed && trimmed !== step.title) {
      updateMutation.mutate({ title: trimmed })
    } else {
      setTitleDraft(step.title)
    }
  }

  const handleTitleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") inputRef.current?.blur()
    if (e.key === "Escape") {
      setTitleDraft(step.title)
      setIsEditingTitle(false)
    }
  }

  return (
    <div
      ref={setNodeRef}
      style={style}
      className={cn(
        "flex items-center gap-3 rounded-lg border bg-background px-3 py-3 shadow-sm",
        selected && "border-primary ring-1 ring-primary",
      )}
    >
      {/* Drag handle, or a lock on the step pinned last */}
      {pinnedLast ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <span
              role="img"
              aria-label={CONFIRM_PINNED_LABEL}
              // biome-ignore lint/a11y/noNoninteractiveTabindex: focusable so keyboard users get the tooltip
              tabIndex={0}
              className="text-muted-foreground/70 shrink-0"
            >
              <Lock className="h-4 w-4" />
            </span>
          </TooltipTrigger>
          <TooltipContent>
            {CONFIRM_PINNED_LABEL}: Review &amp; Confirm can't be moved
          </TooltipContent>
        </Tooltip>
      ) : (
        <button
          type="button"
          className="cursor-grab text-muted-foreground hover:text-foreground shrink-0"
          {...attributes}
          {...listeners}
        >
          <GripVertical className="h-4 w-4" />
        </button>
      )}

      {/* Step icon */}
      {iconResolution.kind === "literal" ? (
        <span
          aria-hidden="true"
          className="flex h-4 w-4 shrink-0 items-center justify-center text-sm leading-none"
        >
          {iconResolution.emoji}
        </span>
      ) : (
        <iconResolution.Icon className="h-4 w-4 text-muted-foreground shrink-0" />
      )}

      {/* Title (inline editable) */}
      <div className="flex-1 min-w-0">
        {isEditingTitle ? (
          <Input
            ref={inputRef}
            value={titleDraft}
            onChange={(e) => setTitleDraft(e.target.value)}
            onBlur={handleTitleBlur}
            onKeyDown={handleTitleKeyDown}
            className="h-7 text-sm px-1"
          />
        ) : (
          <button
            type="button"
            className="text-sm font-medium text-left truncate w-full hover:text-primary transition-colors"
            onClick={handleTitleClick}
          >
            {step.title}
          </button>
        )}
        <p className="text-xs text-muted-foreground">{step.step_type}</p>
        {step.description && (
          <p className="text-xs text-muted-foreground truncate">
            {step.description}
          </p>
        )}
        {templateDef && (
          <p className="text-xs text-muted-foreground/70">
            {templateDef.label}
            {/* Named in the list, not only inside the step, so an operator
                can see which of their steps are on a retired template
                without opening each one. */}
            {templateDef.deprecatedBy && (
              <span className="ml-1.5 text-amber-600">· retired</span>
            )}
          </p>
        )}
      </div>

      {/* Protected badge */}
      {step.protected && (
        <Badge variant="secondary" className="text-xs shrink-0">
          Protected
        </Badge>
      )}

      {/* Enable/disable toggle */}
      <Switch
        checked={step.is_enabled}
        disabled={step.protected}
        onCheckedChange={(checked) =>
          updateMutation.mutate({ is_enabled: checked })
        }
        aria-label={`Toggle ${step.title}`}
      />

      {/* Edit button */}
      <Button
        variant="ghost"
        size="icon"
        className="h-7 w-7 shrink-0"
        onClick={() => onEdit(step)}
      >
        <Pencil className="h-3.5 w-3.5" />
      </Button>
    </div>
  )
}
