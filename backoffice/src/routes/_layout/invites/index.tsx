import { createFileRoute } from "@tanstack/react-router"
import { Info } from "lucide-react"
import { Suspense } from "react"

import { QueryErrorBoundary } from "@/components/Common/QueryErrorBoundary"
import { WorkspaceAlert } from "@/components/Common/WorkspaceAlert"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Skeleton } from "@/components/ui/skeleton"
import { useWorkspace } from "@/contexts/WorkspaceContext"
import useAuth from "@/hooks/useAuth"
import { validateTableSearch } from "@/hooks/useTableSearchParams"
import { AddInviteButton, InvitesTableContent } from "./-InvitesTableContent"

export const Route = createFileRoute("/_layout/invites/")({
  component: Invites,
  validateSearch: validateTableSearch,
  head: () => ({
    meta: [{ title: "Invites - EdgeOS" }],
  }),
})

function Invites() {
  const { isOperatorOrAbove } = useAuth()
  const { selectedPopupId, isContextReady } = useWorkspace()

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Invites</h1>
          <p className="text-muted-foreground">
            Manage invite links with discounts and approval rules
          </p>
        </div>
        {isOperatorOrAbove && isContextReady && <AddInviteButton />}
      </div>
      {isContextReady && (
        <Alert>
          <Info className="h-4 w-4" />
          <AlertTitle>Links into this event</AlertTitle>
          <AlertDescription>
            One link, whoever made it: your team creates them here, attendees
            share their own from the portal. Each one names the way in it opens,
            and that way in decides whether it may be created at all — look in
            the sales flow, not here. Groups are the other thing: a shared link
            for a whole team rather than one person.
          </AlertDescription>
        </Alert>
      )}
      {!isContextReady ? (
        <WorkspaceAlert resource="invites" />
      ) : (
        <QueryErrorBoundary>
          <Suspense fallback={<Skeleton className="h-64 w-full" />}>
            <InvitesTableContent popupId={selectedPopupId} />
          </Suspense>
        </QueryErrorBoundary>
      )}
    </div>
  )
}
