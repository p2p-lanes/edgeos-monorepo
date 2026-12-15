import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { Suspense, useEffect } from "react"
import { QueryErrorBoundary } from "@/components/Common/QueryErrorBoundary"
import { WorkspaceAlert } from "@/components/Common/WorkspaceAlert"
import { Skeleton } from "@/components/ui/skeleton"
import { useWorkspace } from "@/contexts/WorkspaceContext"
import useAuth from "@/hooks/useAuth"
import { EditorContent } from "./-EditorContent"

export const Route = createFileRoute("/_layout/email-templates/$type/edit")({
  component: EditEmailTemplate,
  // Which flow's copy is being edited. Mails a sale produces belong to the
  // flow that made the sale, so the URL has to say which one — otherwise a
  // link to this page means something different depending on who opens it.
  validateSearch: (search: Record<string, unknown>) => ({
    flow: typeof search.flow === "string" ? search.flow : undefined,
  }),
  head: () => ({
    meta: [{ title: "Edit Email Template - EdgeOS" }],
  }),
})

function EditEmailTemplate() {
  const { type } = Route.useParams()
  const { flow } = Route.useSearch()
  const { needsTenantSelection } = useWorkspace()
  const { isOperatorOrAbove, isUserLoading } = useAuth()
  const navigate = useNavigate()

  useEffect(() => {
    if (!isUserLoading && !isOperatorOrAbove) {
      navigate({ to: "/email-templates" })
    }
  }, [isOperatorOrAbove, isUserLoading, navigate])

  if (isUserLoading || !isOperatorOrAbove) {
    return null
  }

  if (needsTenantSelection) {
    return (
      <div className="flex flex-col gap-6">
        <WorkspaceAlert resource="email templates" action="create" />
      </div>
    )
  }

  return (
    <QueryErrorBoundary>
      <Suspense fallback={<Skeleton className="h-96 w-full" />}>
        <EditorContent templateType={type} flowId={flow} />
      </Suspense>
    </QueryErrorBoundary>
  )
}
