"use client"

import { usePathname, useRouter } from "next/navigation"
import { useTranslation } from "react-i18next"
import { MobilePopupSwitcher } from "@/components/MobilePopupSwitcher"
import useResources from "@/hooks/useResources"
import { trackPortalTelemetry } from "@/lib/portal-telemetry"
import { cn } from "@/lib/utils"
import { useCityProvider } from "@/providers/cityProvider"

/**
 * Desktop navigation for the `top_nav` portal shell: the gathering switcher
 * and the gathering's top-level pages as a horizontal bar. Below `lg` the
 * regular off-canvas sidebar takes over, so this bar is desktop-only.
 */
export default function PortalTopNav() {
  const { t } = useTranslation()
  const { resources } = useResources()
  const city = useCityProvider().getCity()
  const router = useRouter()
  const pathname = usePathname()

  const links = resources.filter(
    (resource) => resource.status === "active" && Boolean(resource.path),
  )

  return (
    <div
      data-edgeos-part="top-nav"
      className="portal-chrome hidden h-14 shrink-0 items-center gap-4 border-b border-sidebar-border bg-sidebar px-6 text-sidebar-foreground lg:flex"
    >
      <div className="flex shrink-0 items-center gap-2">
        <span className="max-w-[12rem] truncate text-sm font-semibold">
          {city?.name}
        </span>
        <MobilePopupSwitcher className="inline-flex" />
      </div>
      <nav
        aria-label={t("sidebar.navigation")}
        className="no-scrollbar flex min-w-0 flex-1 items-center gap-1 overflow-x-auto"
      >
        {links.map((resource) => {
          const isActive = resource.path === pathname
          const Icon = resource.icon
          return (
            <button
              key={resource.path}
              type="button"
              data-edgeos-part="nav-item"
              aria-current={isActive ? "page" : undefined}
              onClick={() => {
                if (!resource.path || isActive) return
                trackPortalTelemetry("portal_navigation")
                router.push(resource.path)
              }}
              className={cn(
                "inline-flex shrink-0 items-center gap-2 rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
                isActive
                  ? "bg-sidebar-accent text-sidebar-accent-foreground"
                  : "text-sidebar-foreground/80 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
              )}
            >
              {Icon && <Icon className="size-4" />}
              {resource.name}
            </button>
          )
        })}
      </nav>
    </div>
  )
}
