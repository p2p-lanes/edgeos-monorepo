import { Progress } from "@/components/ui/progress"

interface ProgressBarProps {
  progress: number
}

/**
 * Form completion, pinned to the bottom of the portal's scroll area while
 * the form is on screen. Sticky (not fixed) so it stays inside the page
 * column: it never paints over the sidebar or the theme's footer, and it
 * comes to rest above the footer at the end of the page.
 */
export function ProgressBar({ progress }: ProgressBarProps) {
  return (
    <div
      data-application-progress=""
      className="sticky bottom-0 z-20 mt-8 border-t bg-background/80 backdrop-blur-sm"
    >
      <Progress
        value={progress}
        className="w-full h-2 rounded-none"
        aria-label="Form completion progress"
      />
    </div>
  )
}
