import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { getRouteApi, Link, useNavigate } from "@tanstack/react-router"
import type { ColumnDef, PaginationState } from "@tanstack/react-table"
import { Link2, Plus } from "lucide-react"
import { useEffect, useState } from "react"

import { type InvitePublic, InvitesService, PopupsService } from "@/client"
import { CopyLinkButton } from "@/components/Common/CopyLinkButton"
import { DataTable, SortableHeader } from "@/components/Common/DataTable"
import { EmptyState } from "@/components/Common/EmptyState"
import { FlowNameCell } from "@/components/forms/FlowNameCell"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { useWorkspace } from "@/contexts/WorkspaceContext"
import { useCurrentTenant } from "@/hooks/useCurrentTenant"
import { useTableSearchParams } from "@/hooks/useTableSearchParams"
import { getInvitePortalUrl, getPortalBaseUrl } from "@/lib/portal-urls"

/** Who made the link. The backend has answered for both since referrals
 *  stopped being their own table — an attendee's link is an invite that
 *  carries a referrer instead of a creator. */
export type Issuer = "all" | "admin" | "portal"

const ISSUERS: { value: Issuer; label: string }[] = [
  { value: "admin", label: "Invites" },
  { value: "portal", label: "Referrals" },
]

export function getInvitesQueryOptions(
  popupId: string | null,
  page: number,
  pageSize: number,
  issuer: Issuer = "all",
) {
  return {
    queryFn: () =>
      InvitesService.listInvites({
        popupId: popupId ?? undefined,
        issuer,
        skip: page * pageSize,
        limit: pageSize,
      }),
    queryKey: ["invites", { popupId, page, pageSize, issuer }],
  }
}

export function resetPaginationForIssuerChange(
  pagination: PaginationState,
): PaginationState {
  return { ...pagination, pageIndex: 0 }
}

const routeApi = getRouteApi("/_layout/invites/")

export function AddInviteButton() {
  return (
    <Button asChild>
      <Link to="/invites/new">
        <Plus className="mr-2 h-4 w-4" />
        Add Invite
      </Link>
    </Button>
  )
}

function InviteCopyLink({ invite }: { invite: InvitePublic }) {
  const { data: tenant } = useCurrentTenant()
  const baseUrl = getPortalBaseUrl(tenant)
  const url =
    baseUrl && invite.token ? getInvitePortalUrl(baseUrl, invite.token) : null
  return <CopyLinkButton url={url} iconOnly />
}

/** An attendee link into this popup can come from an attendee of another
 *  popup in the tenant. Naming that popup is how an organiser tells a guest
 *  of their own attendees from one brought in by someone else's. */
function IssuerCell({ invite }: { invite: InvitePublic }) {
  const sourcePopupId = invite.source_popup_id ?? null
  const { data: source } = useQuery({
    queryKey: ["popups", sourcePopupId],
    queryFn: () => PopupsService.getPopup({ popupId: sourcePopupId! }),
    enabled: !!sourcePopupId,
  })
  return (
    <span className="text-sm">
      {invite.issuer_email ?? "—"}
      {sourcePopupId && (
        <span className="block text-xs text-muted-foreground">
          Shared from {source?.name ?? "another popup"}
        </span>
      )}
    </span>
  )
}

function FlowCell({ invite }: { invite: InvitePublic }) {
  const { selectedPopupId } = useWorkspace()
  return (
    <FlowNameCell popupId={selectedPopupId} flowId={invite.sales_flow_id} />
  )
}

const columns: ColumnDef<InvitePublic>[] = [
  {
    accessorKey: "token",
    header: ({ column }) => (
      <SortableHeader label="Link code" column={column} />
    ),
    cell: ({ row }) => (
      <span className="inline-flex items-center gap-2">
        <span className="font-mono text-sm">{row.original.token}</span>
        {row.original.is_disabled && (
          <Badge variant="destructive">Disabled</Badge>
        )}
      </span>
    ),
  },
  {
    // Two invites can look identical and land people in different flows,
    // which decides the form they fill in and the emails they get.
    accessorKey: "sales_flow_id",
    header: "Sales flow",
    cell: ({ row }) => <FlowCell invite={row.original} />,
  },
  {
    // The one thing that used to justify a second screen for the same table.
    accessorKey: "referrer_human_id",
    header: "Issued by",
    cell: ({ row }) => <IssuerCell invite={row.original} />,
  },
  {
    accessorKey: "recipient_email",
    header: "Recipient",
    cell: ({ row }) => (
      <span className="text-sm">
        {row.original.recipient_email ?? (
          <span className="text-muted-foreground">Open</span>
        )}
      </span>
    ),
  },
  {
    accessorKey: "discount_percentage",
    header: ({ column }) => <SortableHeader label="Discount" column={column} />,
    cell: ({ row }) => <span>{row.original.discount_percentage}%</span>,
  },
  {
    accessorKey: "current_uses",
    header: "Uses",
    cell: ({ row }) => (
      <span>
        {row.original.current_uses}
        {row.original.max_uses != null ? ` / ${row.original.max_uses}` : ""}
      </span>
    ),
  },
  {
    accessorKey: "expires_at",
    header: "Expires",
    cell: ({ row }) =>
      row.original.expires_at ? (
        <span className="text-sm">
          {new Date(row.original.expires_at).toLocaleDateString()}
        </span>
      ) : (
        <span className="text-muted-foreground text-sm">Never</span>
      ),
  },
  {
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => (
      <div className="flex justify-end">
        <InviteCopyLink invite={row.original} />
      </div>
    ),
  },
]

export function InvitesTableContent({ popupId }: { popupId: string | null }) {
  const navigate = useNavigate()
  const searchParams = routeApi.useSearch()
  const { pagination, setPagination } = useTableSearchParams(
    searchParams,
    "/invites",
  )

  const [issuer, setIssuer] = useState<Issuer>("admin")
  const [isResettingIssuerPage, setIsResettingIssuerPage] = useState(false)
  const pageIndex = isResettingIssuerPage ? 0 : pagination.pageIndex

  useEffect(() => {
    if (isResettingIssuerPage && pagination.pageIndex === 0) {
      setIsResettingIssuerPage(false)
    }
  }, [isResettingIssuerPage, pagination.pageIndex])

  const handleIssuerChange = (nextIssuer: Issuer) => {
    setIsResettingIssuerPage(true)
    setIssuer(nextIssuer)
    setPagination(resetPaginationForIssuerChange(pagination))
  }

  const { data: invites } = useQuery({
    ...getInvitesQueryOptions(popupId, pageIndex, pagination.pageSize, issuer),
    placeholderData: keepPreviousData,
  })

  if (!invites) return <Skeleton className="h-64 w-full" />

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        {ISSUERS.map((option) => (
          <Button
            key={option.value}
            type="button"
            size="sm"
            variant={issuer === option.value ? "default" : "outline"}
            onClick={() => handleIssuerChange(option.value)}
          >
            {option.label}
          </Button>
        ))}
      </div>
      <DataTable
        columns={columns}
        data={invites.results}
        hiddenOnMobile={["current_uses", "expires_at"]}
        onRowClick={(invite) =>
          navigate({
            to: "/invites/$inviteId/edit",
            params: { inviteId: invite.id },
          })
        }
        serverPagination={{
          total: invites.paging.total,
          pagination: { ...pagination, pageIndex },
          onPaginationChange: setPagination,
        }}
        emptyState={
          <EmptyState
            icon={Link2}
            title="No links yet"
            description="Create a link to offer a discount or an automatic approval, or let attendees share their own from the portal."
            action={<AddInviteButton />}
          />
        }
      />
    </div>
  )
}
