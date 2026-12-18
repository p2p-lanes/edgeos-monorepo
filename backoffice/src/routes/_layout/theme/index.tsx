import { createFileRoute } from "@tanstack/react-router"

import { WorkspaceAlert } from "@/components/Common/WorkspaceAlert"
import { ThemeStudio } from "@/components/theme-studio"
import { useWorkspace } from "@/contexts/WorkspaceContext"
import useAuth from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/theme/")({
  component: ThemePage,
  head: () => ({
    meta: [{ title: "Theme - EdgeOS" }],
  }),
})

function ThemePage() {
  const { isAdmin } = useAuth()
  const { effectiveTenantId, selectedPopupId } = useWorkspace()

  if (!effectiveTenantId) {
    return (
      <div className="p-6 md:p-8">
        <WorkspaceAlert resource="theme" />
      </div>
    )
  }

  if (!isAdmin) {
    return (
      <div className="flex flex-col gap-3 p-6 md:p-8">
        <h1 className="text-2xl font-bold tracking-tight">Theme</h1>
        <p className="text-muted-foreground">
          You need admin permissions to edit the theme.
        </p>
      </div>
    )
  }

  return (
    <ThemeStudio
      key={effectiveTenantId}
      tenantId={effectiveTenantId}
      popupId={selectedPopupId}
    />
  )
}
