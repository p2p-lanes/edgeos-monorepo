import { ArrowUpRight } from "lucide-react"
import { usePathname, useRouter } from "next/navigation"
import { useCallback, useEffect } from "react"
import { useTranslation } from "react-i18next"
import useResources from "@/hooks/useResources"
import { trackPortalTelemetry } from "@/lib/portal-telemetry"
import { useCityProvider } from "@/providers/cityProvider"
import type { Resource, ResourceGroup } from "@/types/resources"
import { Separator } from "../ui/separator"
import { Tooltip, TooltipContent, TooltipTrigger } from "../ui/tooltip"
import GroupsResources from "./Groups/GroupsResources"
import { usePopupGroups } from "./hooks/useGetGroups"
import { usePortalRoutePrefetch } from "./hooks/usePortalRoutePrefetch"
import {
  SidebarContent,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  useSidebar,
} from "./SidebarComponents"
import ResourceMenuItem from "./StatusResource/ResourceMenuItem"

const statusColor = (status: string) => {
  if (status === "pending") return "bg-warning-muted text-warning"
  if (status === "in review") return "bg-info-muted text-info"
  if (status === "accepted") return "bg-success-muted text-success"
  if (status === "rejected") return "bg-destructive/15 text-destructive"
  // Withdrawn and unknown statuses share the neutral chip.
  return "bg-sidebar-foreground/10 text-sidebar-foreground/70"
}

const resourceGroups: ResourceGroup[] = ["commerce", "checkouts", "community"]

interface RoutePrefetch {
  prefetchRoute: (path: string) => void
  prefetchIntent: (path: string) => void
}

const ResourceItem: React.FC<{
  resource: Resource
  level?: number
  onNavigate: (path: string) => void
  pathname: string
  hiddenItems?: string[]
  prefetch: RoutePrefetch
}> = ({
  resource,
  level = 0,
  onNavigate,
  pathname,
  hiddenItems = [],
  prefetch,
}) => {
  const { t } = useTranslation()

  const isActive = resource.path === pathname
  // An item on screen that can be opened: fetch its route ahead of the
  // click, so navigating shows the page (or its loading state) at once.
  const openablePath =
    resource.status === "active" && !isActive ? resource.path : undefined
  const { prefetchRoute, prefetchIntent } = prefetch
  useEffect(() => {
    if (openablePath) prefetchRoute(openablePath)
  }, [openablePath, prefetchRoute])

  return (
    <SidebarMenuItem>
      <Tooltip>
        <TooltipTrigger asChild>
          <ResourceMenuItem
            resource={resource}
            level={level}
            color={statusColor(resource.value as string)}
            onNavigate={onNavigate}
            onIntent={openablePath ? prefetchIntent : undefined}
            isActive={isActive}
          />
        </TooltipTrigger>
        <TooltipContent
          side="right"
          className="portal-sidebar hidden group-data-[collapsible=icon]:block"
        >
          {resource.name}{" "}
          {resource.status === "soon" ? t("sidebar.coming_soon") : ""}
        </TooltipContent>
      </Tooltip>

      {resource.children && (
        <SidebarMenuSub>
          {resource.children
            .filter(
              (child) =>
                !hiddenItems.some((key) =>
                  key === "tracks"
                    ? child.path?.endsWith("/events/tracks")
                    : key === "venues"
                      ? child.path?.endsWith("/events/venues")
                      : false,
                ),
            )
            .map((child) => (
              <ResourceItem
                key={child.name}
                resource={child}
                level={level + 1}
                onNavigate={onNavigate}
                pathname={pathname}
                hiddenItems={hiddenItems}
                prefetch={prefetch}
              />
            ))}
        </SidebarMenuSub>
      )}
    </SidebarMenuItem>
  )
}

const ResourcesMenu = () => {
  const { t } = useTranslation()
  const { resources, doorName } = useResources()
  const city = useCityProvider().getCity()
  const sidebarConfig = city?.sidebar_config as
    | {
        layout?: (
          | {
              id: string
              type: "section"
              title?: string
              group?: "commerce" | "checkouts" | "community"
              items: string[]
              links?: { id: string; label: string; url: string }[]
            }
          | { id: string; type: "item"; resource: string }
        )[]
        hidden_items?: string[]
      }
    | null
    | undefined
  const router = useRouter()
  const pathname = usePathname()
  const { setOpenMobile } = useSidebar()
  const prefetch = usePortalRoutePrefetch()
  // Decide groups visibility from data, not from rendered elements: a section
  // must only render when at least one of its items shows something.
  const popupGroups = usePopupGroups(city?.id)
  const hasGroups = popupGroups.length > 0

  // Every sidebar click closes the mobile sheet, including one on the page
  // already open; only an actual route change is pushed and tracked.
  const handleNavigate = useCallback(
    (path: string) => {
      setOpenMobile(false)
      if (path === pathname) return
      trackPortalTelemetry("portal_navigation")
      router.push(path)
    },
    [router, pathname, setOpenMobile],
  )

  const menuItemKey = (resource: Resource): string | undefined => {
    if (resource.group === "checkouts") return "checkouts"
    const names: Record<string, string> = {
      [t("sidebar.home")]: "home",
      [t("sidebar.application")]: "application",
      [t("sidebar.overview")]: "application",
      [t("sidebar.passes")]: "passes",
      [t("sidebar.orders")]: "orders",
      [t("sidebar.events")]: "events",
      [t("sidebar.agentic_access", { defaultValue: "Agentic access" })]:
        "agentic_access",
      [t("sidebar.attendee_directory")]: "directory",
      [t("sidebar.referrals")]: "referrals",
    }
    return names[resource.name]
  }

  const hiddenItems = sidebarConfig?.hidden_items ?? []
  const configuredLayout = sidebarConfig?.layout

  const renderResourceSection = (group: ResourceGroup) => {
    const groupResources = resources.filter(
      (resource) =>
        resource.status !== "hidden" && (resource.group ?? "general") === group,
    )
    const showGroups = group === "community" && hasGroups
    if (groupResources.length === 0 && !showGroups) return null

    const groupLabelId = `portal-navigation-${group}`
    return (
      <SidebarGroup key={group} aria-labelledby={groupLabelId}>
        <SidebarGroupLabel asChild>
          <h2
            id={groupLabelId}
            data-edgeos-part="eyebrow"
            className="portal-eyebrow px-2 text-[11px] font-semibold tracking-[0.08em] text-sidebar-foreground/70 uppercase"
          >
            {group === "general" && doorName ? doorName : t(`sidebar.${group}`)}
          </h2>
        </SidebarGroupLabel>
        <SidebarGroupContent className="pt-1">
          <SidebarMenu>
            {groupResources.map((resource) => (
              <ResourceItem
                key={resource.path ?? resource.name}
                resource={resource}
                onNavigate={handleNavigate}
                pathname={pathname}
                hiddenItems={hiddenItems}
                prefetch={prefetch}
              />
            ))}
            {showGroups && (
              <GroupsResources
                groups={popupGroups}
                onNavigate={handleNavigate}
              />
            )}
          </SidebarMenu>
        </SidebarGroupContent>
      </SidebarGroup>
    )
  }

  const renderResource = (resourceKey: string, keyPrefix: string) => {
    if (resourceKey === "groups") {
      if (!hasGroups) return []
      return [
        <GroupsResources
          key={`${keyPrefix}-groups`}
          groups={popupGroups}
          onNavigate={handleNavigate}
        />,
      ]
    }
    return resources
      .filter(
        (resource) =>
          resource.status !== "hidden" && menuItemKey(resource) === resourceKey,
      )
      .map((resource) => (
        <ResourceItem
          key={`${keyPrefix}-${resource.path ?? resource.name}`}
          resource={resource}
          onNavigate={handleNavigate}
          pathname={pathname}
          hiddenItems={hiddenItems}
          prefetch={prefetch}
        />
      ))
  }

  const renderConfiguredSection = (section: {
    id: string
    title?: string
    group?: ResourceGroup
    items: string[]
    links?: { id: string; label: string; url: string }[]
  }) => {
    const children = section.items.flatMap((key) =>
      renderResource(key, section.id),
    )
    const links = (section.links ?? []).filter(
      (link) =>
        link.url.trim() !== "" &&
        !/^(javascript|data|vbscript):/i.test(link.url.trim()),
    )
    if (children.length === 0 && links.length === 0) return null
    const labelId = `portal-navigation-${section.id}`
    return (
      <SidebarGroup key={section.id} aria-labelledby={labelId}>
        <SidebarGroupLabel asChild>
          <h2
            id={labelId}
            data-edgeos-part="eyebrow"
            className="portal-eyebrow px-2 text-[11px] font-semibold tracking-[0.08em] text-sidebar-foreground/70 uppercase"
          >
            {section.title?.trim() ||
              (section.group ? t(`sidebar.${section.group}`) : "Section")}
          </h2>
        </SidebarGroupLabel>
        <SidebarGroupContent className="pt-1">
          <SidebarMenu>
            {children}
            {links.map((link) => {
              // A link saved without a label still needs an accessible name.
              const label = link.label.trim() || link.url.trim()
              return (
                <SidebarMenuItem key={link.id}>
                  <SidebarMenuButton asChild tooltip={label} className="py-5">
                    <a
                      data-edgeos-part="nav-item"
                      href={link.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      aria-label={label}
                    >
                      {/* Same leading icon slot as the other items, so labels
                          line up and the collapsed sidebar still shows it. */}
                      <ArrowUpRight
                        aria-hidden="true"
                        className="mr-2 size-4"
                      />
                      <span className="group-data-[collapsible=icon]:hidden">
                        {label}
                      </span>
                    </a>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              )
            })}
          </SidebarMenu>
        </SidebarGroupContent>
      </SidebarGroup>
    )
  }

  const renderStandaloneResource = (block: {
    id: string
    resource: string
  }) => {
    const children = renderResource(block.resource, block.id)
    if (children.length === 0) return null
    return (
      <SidebarGroup key={block.id}>
        <SidebarGroupContent className="pt-1">
          <SidebarMenu>{children}</SidebarMenu>
        </SidebarGroupContent>
      </SidebarGroup>
    )
  }

  const navigationBlocks = configuredLayout
    ? configuredLayout.map((block) =>
        block.type === "section"
          ? renderConfiguredSection(block)
          : renderStandaloneResource(block),
      )
    : resourceGroups.map((group) => renderResourceSection(group))
  const hasVisibleNavigation = navigationBlocks.some(Boolean)

  return (
    <SidebarContent>
      <nav aria-label={t("sidebar.navigation")}>
        {navigationBlocks}
        {hasVisibleNavigation && <Separator className="my-4" />}
      </nav>
    </SidebarContent>
  )
}
export default ResourcesMenu
