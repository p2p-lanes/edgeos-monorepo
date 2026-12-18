"use client"

import {
  DropdownMenu,
  DropdownMenuTrigger,
} from "@radix-ui/react-dropdown-menu"
import { ChevronsUpDown } from "lucide-react"
import Image from "next/image"
import { useRouter } from "next/navigation"
import { useCallback } from "react"
import { useTranslation } from "react-i18next"
import type { PopupPublic } from "@/client"
import { Badge } from "@/components/ui/badge"
import { formatGatheringDate } from "@/helpers/dates"
import { imageOptimization } from "@/lib/image-optimization"
import { isPopupEnded } from "@/lib/popup-status"
import { cn } from "@/lib/utils"
import { useCityProvider } from "@/providers/cityProvider"
import { DropdownMenuContent, DropdownMenuItem } from "./DropdownMenu"
import {
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "./SidebarComponents"

const PopupsMenu = () => {
  const { getCity, getPopups, popupsLoaded } = useCityProvider()
  const { state, setOpenMobile } = useSidebar()
  const router = useRouter()
  const { t } = useTranslation()
  const isCollapsed = state === "collapsed"
  const city = getCity()
  const popups = getPopups()
  const cityDate = formatGatheringDate(city?.start_date, {
    day: "numeric",
    month: "long",
    year: "numeric",
  })

  const handleClickCity = useCallback(
    (popup: PopupPublic) => {
      setOpenMobile(false)
      router.replace(`/portal/${popup.slug}`)
    },
    [router, setOpenMobile],
  )

  if (popupsLoaded && popups.length === 0) return null

  return (
    <SidebarHeader
      data-edgeos-part="sidebar-header"
      className="border-b border-sidebar-border p-2"
    >
      <SidebarMenu>
        <SidebarMenuItem>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <SidebarMenuButton
                size="lg"
                className="h-full w-full justify-between rounded-lg px-2 py-2"
                tooltip={isCollapsed ? city?.name : undefined}
              >
                {!popups.length || !city ? (
                  <div className="flex items-center gap-3">
                    <div className="flex aspect-square size-8 animate-pulse items-center justify-center rounded-lg bg-sidebar-accent" />
                    {!isCollapsed && (
                      <div className="flex flex-col gap-0.5">
                        <div className="h-4 w-24 animate-pulse rounded bg-sidebar-accent" />
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="flex min-w-0 items-center gap-3">
                    <div
                      data-edgeos-part="popup-switcher-icon"
                      className={cn(
                        "relative shrink-0 rounded-lg",
                        isCollapsed ? "size-8" : "size-12",
                      )}
                    >
                      {city.icon_url ? (
                        <Image
                          src={city.icon_url}
                          alt={city.name ?? "Popup icon"}
                          fill
                          sizes="48px"
                          // Above the fold on every portal page; lazy loading
                          // made it the page's late Largest Contentful Paint.
                          loading="eager"
                          // Contain, not cover: icons are not always square.
                          className="rounded-lg object-contain"
                          {...imageOptimization(city.icon_url)}
                        />
                      ) : (
                        <div
                          className={cn(
                            "flex items-center justify-center rounded-lg bg-sidebar-primary font-bold text-sidebar-primary-foreground",
                            isCollapsed ? "size-8 text-sm" : "size-12 text-lg",
                          )}
                        >
                          {city.name?.charAt(0) ?? "?"}
                        </div>
                      )}
                    </div>
                    {!isCollapsed && (
                      <div className="flex min-w-0 flex-col gap-0.5 overflow-hidden text-sm">
                        <span
                          title={city.name ?? undefined}
                          className="line-clamp-2 break-words font-semibold leading-snug text-sidebar-foreground"
                        >
                          {city.name}
                        </span>
                        <span className="text-xs text-sidebar-foreground/70">
                          {city.location}
                        </span>
                        {cityDate && (
                          <span className="text-xs text-sidebar-foreground/70">
                            {cityDate}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                )}
                {!isCollapsed && (
                  <ChevronsUpDown className="size-4 shrink-0 opacity-50" />
                )}
              </SidebarMenuButton>
            </DropdownMenuTrigger>
            <DropdownMenuContent
              side="bottom"
              align="start"
              alignOffset={-4}
              sideOffset={4}
              className="portal-sidebar w-[calc(var(--radix-dropdown-menu-trigger-width)+0.5rem)]"
            >
              {popups.map((popup: PopupPublic) => (
                <DropdownMenuItem
                  key={popup.name}
                  selected={popup.slug === city?.slug}
                  aria-current={popup.slug === city?.slug ? "page" : undefined}
                  className="cursor-pointer"
                  onClick={() => handleClickCity(popup)}
                >
                  <span className="flex w-full items-center justify-between gap-2">
                    <span className="truncate">{popup.name}</span>
                    {isPopupEnded(popup) && (
                      <Badge variant="secondary" className="shrink-0">
                        {t("recap.status_badge")}
                      </Badge>
                    )}
                  </span>
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        </SidebarMenuItem>
      </SidebarMenu>
    </SidebarHeader>
  )
}
export default PopupsMenu
