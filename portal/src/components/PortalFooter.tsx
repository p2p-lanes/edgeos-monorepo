import { cn } from "@/lib/utils"

/**
 * The theme's optional `branding.footer_text`, closing every portal page.
 * Shared by the live portal (`PortalShell`) and the studio preview chrome, so
 * Custom CSS keyed on `data-edgeos-part="footer"` looks the same in both.
 */
export function PortalFooter({
  text,
  className,
}: {
  text: string
  className?: string
}) {
  return (
    <footer
      data-edgeos-part="footer"
      className={cn(
        "shrink-0 border-t border-border/60 px-6 py-4 text-center text-xs text-muted-foreground",
        // The floating help button sits over the footer's corner once the
        // page is scrolled to its end: keep the text clear of it, on both
        // sides so it stays centered.
        "[body:has([data-portal-help-button])_&]:px-20",
        className,
      )}
    >
      {text}
    </footer>
  )
}

export default PortalFooter
