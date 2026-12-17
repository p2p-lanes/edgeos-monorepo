import { RotateCcw } from "lucide-react"
import { Button } from "@/components/ui/button"

export function SectionHeader({
  title,
  description,
  hasOverride,
  onReset,
  resetLabel = "Reset section",
}: {
  title: string
  description?: string
  hasOverride?: boolean
  onReset?: () => void
  resetLabel?: string
}) {
  return (
    <div className="flex items-start justify-between gap-2 pb-1">
      <div className="min-w-0 flex-1">
        <h3 className="text-xs font-semibold tracking-tight text-foreground">
          {title}
        </h3>
        {description && (
          <p className="mt-0.5 text-[11px] leading-snug text-muted-foreground">
            {description}
          </p>
        )}
      </div>
      {hasOverride && onReset && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-6 shrink-0 gap-1 whitespace-nowrap px-1.5 text-[11px] text-muted-foreground hover:text-foreground"
          onClick={onReset}
        >
          <RotateCcw className="h-3 w-3" />
          {resetLabel}
        </Button>
      )}
    </div>
  )
}
