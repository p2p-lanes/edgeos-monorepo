import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { Suspense, useCallback } from "react"
import { QueryErrorBoundary } from "@/components/Common/QueryErrorBoundary"
import { WorkspaceAlert } from "@/components/Common/WorkspaceAlert"
import { Skeleton } from "@/components/ui/skeleton"
import { useWorkspace } from "@/contexts/WorkspaceContext"
import useAuth from "@/hooks/useAuth"
import { rememberFlow, useFlowScope } from "@/hooks/useFlowScope"
import { TemplateList } from "./-TemplateList"

export const Route = createFileRoute("/_layout/email-templates/")({
  component: EmailTemplatesPage,
  // The sale mails on this page belong to one flow, so the address names
  // it. The gathering mails below them do not move with it.
  validateSearch: (raw: Record<string, unknown>) => ({
    ...(typeof raw.flow === "string" && raw.flow ? { flow: raw.flow } : {}),
  }),
  head: () => ({
    meta: [{ title: "Email Templates - EdgeOS" }],
  }),
})

function EmailTemplatesPage() {
  const { needsTenantSelection, needsPopupSelection, selectedPopupId } =
    useWorkspace()
  const { isOperatorOrAbove } = useAuth()
  const navigate = useNavigate()
  const { flow: flowParam } = Route.useSearch()

  // The route owns the address. TemplateList only renders what it is given,
  // which is also why it can be tested without a router around it.
  const adoptFlow = useCallback(
    (nextFlowId: string) => {
      navigate({
        to: "/email-templates",
        search: { flow: nextFlowId },
        replace: true,
      })
    },
    [navigate],
  )
  const {
    flows,
    activeFlowId,
    isLoading: flowsLoading,
  } = useFlowScope(selectedPopupId ?? undefined, flowParam, adoptFlow)

  if (!isOperatorOrAbove) {
    return (
      <div className="flex flex-col gap-6 p-6">
        <h1 className="text-2xl font-bold tracking-tight">Email Templates</h1>
        <p className="text-muted-foreground">
          You need admin permissions to manage email templates.
        </p>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      {needsTenantSelection && <WorkspaceAlert resource="email templates" />}
      {needsPopupSelection && (
        <WorkspaceAlert resource="gathering-scoped email templates" />
      )}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Email Templates</h1>
          <p className="text-muted-foreground">
            Customize the emails sent to applicants and attendees
          </p>
        </div>
      </div>
      {!needsTenantSelection && (
        <QueryErrorBoundary>
          <Suspense fallback={<Skeleton className="h-64 w-full" />}>
            <TemplateList
              flowId={activeFlowId}
              flows={flows}
              flowsLoading={flowsLoading}
              onSelectFlow={(nextFlowId) => {
                if (selectedPopupId) rememberFlow(selectedPopupId, nextFlowId)
                navigate({
                  to: "/email-templates",
                  search: { flow: nextFlowId },
                })
              }}
            />
          </Suspense>
        </QueryErrorBoundary>
      )}
    </div>
  )
}
