import { Users } from "lucide-react"
import { useTranslation } from "react-i18next"
import type { MyGroupPublic } from "@/client"
import { useCityProvider } from "@/providers/cityProvider"
import ResourceMenuItem from "../StatusResource/ResourceMenuItem"

/**
 * Sidebar links to the person's groups for the current popup. The caller
 * passes the groups already filtered by popup (see `usePopupGroups`) so it can
 * decide whether the surrounding section has anything to show.
 */
const GroupsResources = ({
  groups,
  onNavigate,
}: {
  groups: MyGroupPublic[]
  onNavigate: (path: string) => void
}) => {
  const { t } = useTranslation()
  const { getCity } = useCityProvider()
  const city = getCity()

  if (groups.length === 0) return null

  return (
    <div className="ml-2 flex flex-col">
      <p
        data-edgeos-part="eyebrow"
        className="mb-2 text-xs font-medium text-sidebar-foreground/70"
      >
        {t("sidebar.groups")}
      </p>
      {groups.map((group) => (
        <ResourceMenuItem
          key={group.id}
          resource={{
            name: group.name,
            icon: Users,
            status: "active",
            path: `/portal/${city?.slug}/groups/${group.id}`,
          }}
          level={0}
          color="bg-gray-100 text-gray-800"
          onNavigate={onNavigate}
          isGroup
        />
      ))}
    </div>
  )
}
export default GroupsResources
