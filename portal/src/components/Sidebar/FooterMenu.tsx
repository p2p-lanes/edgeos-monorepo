import { Github, Star, User } from "lucide-react"
import { useRouter } from "next/navigation"
import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"
import {
  SidebarFooter,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "./SidebarComponents"

const REPO_URL = "https://github.com/p2p-lanes/EdgeOS"

const STARS_CACHE_KEY = "edgeos:github-stars"
const STARS_CACHE_TTL_MS = 60 * 60 * 1000

function readCachedStars(): number | null {
  try {
    const raw = window.sessionStorage.getItem(STARS_CACHE_KEY)
    if (!raw) return null
    const { count, at } = JSON.parse(raw) as { count?: unknown; at?: unknown }
    if (typeof count !== "number" || typeof at !== "number") return null
    return Date.now() - at < STARS_CACHE_TTL_MS ? count : null
  } catch {
    return null
  }
}

/**
 * The repo's star count, or null when GitHub can't give one. GitHub answers
 * a rate-limited or failed request with an error body that has no
 * `stargazers_count`; reading it as a count rendered an empty star badge.
 * The count is kept for the session so every page load doesn't spend the
 * visitor's small unauthenticated GitHub quota.
 */
async function getGitHubStars(): Promise<number | null> {
  const cached = readCachedStars()
  if (cached !== null) return cached
  try {
    const response = await fetch(
      "https://api.github.com/repos/p2p-lanes/EdgeOS",
    )
    if (!response.ok) return null
    const data = (await response.json()) as { stargazers_count?: unknown }
    const count = data.stargazers_count
    if (typeof count !== "number") return null
    try {
      window.sessionStorage.setItem(
        STARS_CACHE_KEY,
        JSON.stringify({ count, at: Date.now() }),
      )
    } catch {
      // Storage full or blocked: the count still shows, just uncached.
    }
    return count
  } catch {
    return null
  }
}

const FooterMenu = () => {
  const { t } = useTranslation()
  const router = useRouter()
  const { setOpenMobile } = useSidebar()
  const [stars, setStars] = useState<number | null>(null)

  useEffect(() => {
    const fetchStars = async () => {
      const count = await getGitHubStars()
      setStars(count)
    }

    fetchStars()
  }, [])

  return (
    <SidebarFooter data-edgeos-part="sidebar-footer">
      <SidebarMenu>
        {stars !== null && (
          <SidebarMenuItem>
            <SidebarMenuButton
              onClick={() =>
                window.open(REPO_URL, "_blank", "noopener,noreferrer")
              }
            >
              <Github className="size-4" />
              <span className="ml-3 text-xs font-semibold group-data-[collapsible=icon]:hidden">
                EdgeOS
              </span>
              <div className="ml-auto flex items-center gap-1 group-data-[collapsible=icon]:hidden">
                <Star className="size-3.5 fill-amber-400 text-amber-400" />
                <span className="font-medium">{stars}</span>
              </div>
            </SidebarMenuButton>
          </SidebarMenuItem>
        )}
        <SidebarMenuItem>
          <SidebarMenuButton
            className="mb-4 mt-4"
            onClick={() => {
              setOpenMobile(false)
              router.push("/portal/profile")
            }}
          >
            <User className="size-4" />
            <span className="text-sm font-medium">
              {t("profile.my_profile")}
            </span>
          </SidebarMenuButton>
        </SidebarMenuItem>
      </SidebarMenu>
    </SidebarFooter>
  )
}
export default FooterMenu
