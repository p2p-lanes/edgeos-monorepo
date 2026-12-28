import { ArrowUpRight, Calendar, House, Link, MapPin } from "lucide-react"
import type { ComponentType } from "react"
import {
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "./SidebarComponents"

export type SidebarLinkIcon = "house" | "calendar" | "map-pin" | "link"

export type SidebarExternalLinkConfig = {
  id: string
  label: string
  url: string
  icon?: SidebarLinkIcon | null
}

const ICONS: Record<SidebarLinkIcon, ComponentType<{ className?: string }>> = {
  house: House,
  calendar: Calendar,
  "map-pin": MapPin,
  link: Link,
}

const MAX_URL = 2048

const isSafeHttpsUrl = (url: string): boolean => {
  if (url.length === 0 || url.length > MAX_URL) return false
  // biome-ignore lint/suspicious/noControlCharactersInRegex: rejecting controls is the point
  if (/[\s\\\u0000-\u001f\u007f-\u009f]/.test(url)) return false
  const authority = /^https:\/\/([^/?#]+)/i.exec(url)?.[1]
  if (!authority || authority.includes("@")) return false
  try {
    const parsed = new URL(url)
    return parsed.hostname !== ""
  } catch {
    return false
  }
}

export const isRenderableSidebarLink = (
  link: SidebarExternalLinkConfig,
): boolean =>
  link != null &&
  typeof link.id === "string" &&
  typeof link.label === "string" &&
  typeof link.url === "string" &&
  isSafeHttpsUrl(link.url)

const SidebarExternalLink: React.FC<{ link: SidebarExternalLinkConfig }> = ({
  link,
}) => {
  const { setOpenMobile } = useSidebar()
  const label = link.label.trim() || link.url
  const Icon =
    link.icon && Object.hasOwn(ICONS, link.icon) ? ICONS[link.icon] : Link

  return (
    <SidebarMenuItem>
      <SidebarMenuButton asChild tooltip={label} className="py-5">
        <a
          data-edgeos-part="nav-item"
          aria-label={`${label} (opens in a new tab)`}
          href={link.url}
          target="_blank"
          rel="noopener noreferrer"
          onClick={() => setOpenMobile(false)}
        >
          <Icon aria-hidden="true" className="mr-2 size-4" />
          <span className="truncate group-data-[collapsible=icon]:hidden">
            {label}
            <span className="sr-only"> (opens in a new tab)</span>
          </span>
          <ArrowUpRight
            aria-hidden="true"
            className="ml-auto !size-3.5 text-muted-foreground group-data-[collapsible=icon]:hidden"
          />
        </a>
      </SidebarMenuButton>
    </SidebarMenuItem>
  )
}

export default SidebarExternalLink
