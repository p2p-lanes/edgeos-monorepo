import { Eye } from "lucide-react"
import type { ReactNode } from "react"
import { Button } from "@/components/ui/button"

export function TicketingStepsHeader({
  onPreview,
  scopeBar,
}: {
  onPreview: () => void
  scopeBar: ReactNode
}) {
  return (
    <>
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Ticketing Steps</h1>
          <p className="text-muted-foreground">
            Drag to reorder steps, toggle to enable/disable, click the title to
            rename
          </p>
        </div>
        <Button variant="outline" onClick={onPreview} className="shrink-0">
          <Eye className="mr-2 h-4 w-4" />
          Preview checkout
        </Button>
      </div>
      {scopeBar}
    </>
  )
}
