import { Lock } from "lucide-react"
import { useTranslation } from "react-i18next"
import { cn } from "@/lib/utils"
import type { Resource } from "@/types/resources"
import { SidebarMenuButton } from "../SidebarComponents"

interface ResourceMenuItemProps {
  resource: Resource
  level?: number
  color: string
  onNavigate: (path: string) => void
  isGroup?: boolean
  isActive?: boolean
  cartCount?: number
}

const ResourceMenuItem = ({
  resource,
  level = 0,
  color,
  onNavigate,
  isGroup = false,
  isActive = false,
  cartCount = 0,
}: ResourceMenuItemProps) => {
  const { t } = useTranslation()
  const { status } = resource

  const handleClick = () => {
    if (status === "active" && resource.path) {
      onNavigate(resource.path)
    }
  }

  if (status === "inactive") {
    return (
      <SidebarMenuButton
        data-edgeos-part="nav-item"
        className={cn(
          "pointer-events-none cursor-default",
          isGroup ? "py-2" : "py-5",
          level > 0 && "pl-6",
        )}
      >
        {resource.icon && <resource.icon className="mr-2 size-4" />}
        <span className="group-data-[collapsible=icon]:hidden">
          {resource.name}
        </span>
        {resource.value && (
          <span className={cn("ml-auto rounded-full px-2 py-1 text-xs", color)}>
            {resource.value}
          </span>
        )}
      </SidebarMenuButton>
    )
  }

  const isDisabled = status === "disabled" || status === "soon"

  return (
    <SidebarMenuButton
      data-edgeos-part="nav-item"
      disabled={isDisabled}
      isActive={isActive}
      aria-current={isActive ? "page" : undefined}
      aria-label={
        cartCount > 0
          ? t("sidebar.cart_items_aria", {
              name: resource.name,
              count: cartCount,
            })
          : resource.name
      }
      onClick={handleClick}
      className={cn(isGroup ? "py-2" : "py-5", level > 0 && "pl-6")}
    >
      {resource.icon && <resource.icon className="mr-2 size-4" />}
      <span className="group-data-[collapsible=icon]:hidden">
        {resource.name}
      </span>
      {cartCount > 0 && (
        <span
          className={cn(
            "ml-auto flex h-5 min-w-5 shrink-0 items-center justify-center rounded-full px-1 text-xs font-medium tabular-nums group-data-[collapsible=icon]:hidden",
            // The active entry is already filled with the primary color.
            isActive
              ? "bg-sidebar-primary-foreground text-sidebar-primary"
              : "bg-sidebar-primary text-sidebar-primary-foreground",
          )}
        >
          {cartCount}
        </span>
      )}
      {status === "soon" && (
        <span className="ml-auto rounded-md bg-sidebar-foreground/10 px-1.5 py-0.5 text-xs text-sidebar-foreground/70 group-data-[collapsible=icon]:hidden">
          {t("sidebar.soon_badge")}
        </span>
      )}
      {status === "disabled" && (
        <Lock className="ml-auto size-3.5 text-sidebar-foreground/70 group-data-[collapsible=icon]:hidden" />
      )}
      {resource.value && (
        <span className={cn("ml-auto rounded-full px-2 py-1 text-xs", color)}>
          {resource.value}
        </span>
      )}
    </SidebarMenuButton>
  )
}

export default ResourceMenuItem
