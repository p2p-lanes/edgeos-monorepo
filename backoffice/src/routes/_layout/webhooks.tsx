import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"
import {
  AlertTriangle,
  Check,
  Copy,
  KeyRound,
  MoreHorizontal,
  Pencil,
  Plus,
  Send,
  Trash2,
  Webhook,
} from "lucide-react"
import { useState } from "react"

import {
  type OutboundWebhookCreate,
  type OutboundWebhookPublic,
  OutboundWebhooksService,
  type OutboundWebhookUpdate,
  PopupsService,
} from "@/client"
import { DataTable } from "@/components/Common/DataTable"
import { EmptyState } from "@/components/Common/EmptyState"
import { QueryErrorBoundary } from "@/components/Common/QueryErrorBoundary"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import useAuth from "@/hooks/useAuth"
import useCustomToast from "@/hooks/useCustomToast"
import { createErrorHandler } from "@/utils"

const QUERY_KEY = ["outbound-webhooks"]
const ALL_POPUPS = "__all__"

const EVENT_LABELS: Record<string, string> = {
  "payment.approved": "Payment confirmed",
}
const EVENT_TYPES = Object.keys(EVENT_LABELS)

export const Route = createFileRoute("/_layout/webhooks")({
  component: WebhooksPage,
  head: () => ({
    meta: [{ title: "Webhooks - EdgeOS" }],
  }),
})

function eventLabel(type: string): string {
  return EVENT_LABELS[type] ?? type
}

function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  })
}

function CopyButton({ value }: { value: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      onClick={() => {
        navigator.clipboard.writeText(value)
        setCopied(true)
        setTimeout(() => setCopied(false), 2000)
      }}
    >
      {copied ? (
        <>
          <Check className="mr-2 h-4 w-4" />
          Copied
        </>
      ) : (
        <>
          <Copy className="mr-2 h-4 w-4" />
          Copy secret
        </>
      )}
    </Button>
  )
}

function RevealSecretDialog({
  secret,
  title,
  onClose,
}: {
  secret: string
  title: string
  onClose: () => void
}) {
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>
            Use this secret to check the signature on each delivery. It won't be
            shown again.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <div className="flex items-center gap-2 rounded-md border bg-muted p-3">
            <AlertTriangle className="h-4 w-4 shrink-0 text-warning" />
            <p className="text-xs text-muted-foreground">
              Copy it now. Once you close this window, you can only replace it
              with a new one.
            </p>
          </div>
          <div className="rounded-md border bg-background p-3 font-mono text-sm break-all select-all">
            {secret}
          </div>
          <CopyButton value={secret} />
        </div>
        <DialogFooter>
          <Button onClick={onClose}>I have saved it</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function WebhookFormDialog({
  webhook,
  onClose,
  onCreated,
}: {
  webhook: OutboundWebhookPublic | null
  onClose: () => void
  onCreated?: (secret: string) => void
}) {
  const { showErrorToast, showSuccessToast } = useCustomToast()
  const queryClient = useQueryClient()
  const isEdit = webhook !== null

  const [name, setName] = useState(webhook?.name ?? "")
  const [popupId, setPopupId] = useState(webhook?.popup_id ?? ALL_POPUPS)
  const [url, setUrl] = useState("")
  const [eventTypes, setEventTypes] = useState<string[]>(
    webhook?.event_types ?? ["payment.approved"],
  )
  const [enabled, setEnabled] = useState(webhook?.enabled ?? false)
  const [errors, setErrors] = useState<Record<string, string>>({})

  const { data: popups } = useQuery({
    queryKey: ["popups", { limit: 100 }],
    queryFn: () => PopupsService.listPopups({ limit: 100 }),
  })

  const createMutation = useMutation({
    mutationFn: (data: OutboundWebhookCreate) =>
      OutboundWebhooksService.createOutboundWebhook({ requestBody: data }),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEY })
      onCreated?.(result.signing_secret)
    },
    onError: createErrorHandler(showErrorToast),
  })

  const updateMutation = useMutation({
    mutationFn: (data: OutboundWebhookUpdate) =>
      OutboundWebhooksService.updateOutboundWebhook({
        webhookId: webhook!.id,
        requestBody: data,
      }),
    onSuccess: () => {
      showSuccessToast("Webhook saved")
      queryClient.invalidateQueries({ queryKey: QUERY_KEY })
      onClose()
    },
    onError: createErrorHandler(showErrorToast),
  })

  function toggleEvent(type: string, checked: boolean) {
    setEventTypes((prev) =>
      checked ? [...prev, type] : prev.filter((t) => t !== type),
    )
    setErrors((e) => ({ ...e, events: "" }))
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    const next: Record<string, string> = {}
    if (!name.trim()) next.name = "Name is required"
    if (!isEdit && !url.trim()) next.url = "URL is required"
    if (url.trim() && !/^https?:\/\//i.test(url.trim()))
      next.url = "URL must start with http:// or https://"
    if (eventTypes.length === 0) next.events = "Select at least one event"
    setErrors(next)
    if (Object.keys(next).length > 0) return

    const popup_id = popupId === ALL_POPUPS ? null : popupId
    if (isEdit) {
      updateMutation.mutate({
        name: name.trim(),
        popup_id,
        event_types: eventTypes as OutboundWebhookCreate["event_types"],
        enabled,
        ...(url.trim() ? { url: url.trim() } : {}),
      })
    } else {
      createMutation.mutate({
        name: name.trim(),
        popup_id,
        url: url.trim(),
        event_types: eventTypes as OutboundWebhookCreate["event_types"],
        enabled,
      })
    }
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-xl max-h-[90vh] overflow-y-auto">
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>{isEdit ? "Edit webhook" : "Add webhook"}</DialogTitle>
            <DialogDescription>
              EdgeOS sends a signed HTTP POST to this URL when the event
              happens. Slack incoming webhook URLs work as they are.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-5 py-4">
            <div className="space-y-2">
              <Label htmlFor="webhook-name">Name</Label>
              <Input
                id="webhook-name"
                placeholder="e.g. Sales alerts in Slack"
                value={name}
                onChange={(e) => {
                  setName(e.target.value)
                  setErrors((er) => ({ ...er, name: "" }))
                }}
              />
              {errors.name && (
                <p className="text-sm text-destructive">{errors.name}</p>
              )}
            </div>

            <div className="space-y-2">
              <Label htmlFor="webhook-popup">Gathering</Label>
              <Select value={popupId} onValueChange={setPopupId}>
                <SelectTrigger id="webhook-popup" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={ALL_POPUPS}>All popups</SelectItem>
                  {(popups?.results ?? []).map((p) => (
                    <SelectItem key={p.id} value={p.id}>
                      {p.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-2">
              <Label htmlFor="webhook-url">URL</Label>
              <Input
                id="webhook-url"
                type="url"
                autoComplete="off"
                placeholder={
                  isEdit
                    ? `Unchanged (${webhook.url_display})`
                    : "https://hooks.slack.com/services/…"
                }
                value={url}
                onChange={(e) => {
                  setUrl(e.target.value)
                  setErrors((er) => ({ ...er, url: "" }))
                }}
              />
              <p className="text-xs text-muted-foreground">
                {isEdit
                  ? "The saved URL is hidden. Leave this empty to keep it."
                  : "It is stored encrypted and never shown in full again."}
              </p>
              {errors.url && (
                <p className="text-sm text-destructive">{errors.url}</p>
              )}
            </div>

            <div className="space-y-2">
              <Label>Events</Label>
              {EVENT_TYPES.map((type) => (
                <div key={type} className="flex items-center gap-2">
                  <Checkbox
                    id={`webhook-event-${type}`}
                    checked={eventTypes.includes(type)}
                    onCheckedChange={(c) => toggleEvent(type, c === true)}
                  />
                  <Label
                    htmlFor={`webhook-event-${type}`}
                    className="cursor-pointer font-normal"
                  >
                    {eventLabel(type)}
                  </Label>
                </div>
              ))}
              {errors.events && (
                <p className="text-sm text-destructive">{errors.events}</p>
              )}
            </div>

            <div className="flex items-center justify-between rounded-md border p-3">
              <div>
                <Label htmlFor="webhook-enabled">Enabled</Label>
                <p className="text-xs text-muted-foreground">
                  {webhook
                    ? "Turn off to pause deliveries."
                    : "Send a test first, then turn it on to start deliveries."}
                </p>
              </div>
              <Switch
                id="webhook-enabled"
                checked={enabled}
                onCheckedChange={setEnabled}
              />
            </div>
          </div>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <LoadingButton
              type="submit"
              loading={createMutation.isPending || updateMutation.isPending}
            >
              {isEdit ? "Save" : "Add webhook"}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function DeleteDialog({
  webhook,
  onClose,
}: {
  webhook: OutboundWebhookPublic
  onClose: () => void
}) {
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const queryClient = useQueryClient()

  const deleteMutation = useMutation({
    mutationFn: () =>
      OutboundWebhooksService.deleteOutboundWebhook({ webhookId: webhook.id }),
    onSuccess: () => {
      showSuccessToast("Webhook deleted")
      queryClient.invalidateQueries({ queryKey: QUERY_KEY })
      onClose()
    },
    onError: createErrorHandler(showErrorToast),
  })

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete webhook</DialogTitle>
          <DialogDescription>
            Delete &ldquo;{webhook.name}&rdquo;? Nothing more will be sent to
            it. This cannot be undone.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <LoadingButton
            variant="destructive"
            loading={deleteMutation.isPending}
            onClick={() => deleteMutation.mutate()}
          >
            Delete
          </LoadingButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function RotateDialog({
  webhook,
  onClose,
  onRotated,
}: {
  webhook: OutboundWebhookPublic
  onClose: () => void
  onRotated: (secret: string) => void
}) {
  const { showErrorToast } = useCustomToast()

  const rotateMutation = useMutation({
    mutationFn: () =>
      OutboundWebhooksService.rotateOutboundWebhookSecret({
        webhookId: webhook.id,
      }),
    onSuccess: (result) => onRotated(result.signing_secret),
    onError: createErrorHandler(showErrorToast),
  })

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Rotate secret</DialogTitle>
          <DialogDescription>
            &ldquo;{webhook.name}&rdquo; will get a new signing secret. The old
            one stops working right away, so update the receiver too.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <LoadingButton
            loading={rotateMutation.isPending}
            onClick={() => rotateMutation.mutate()}
          >
            Rotate secret
          </LoadingButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function EnabledSwitch({ webhook }: { webhook: OutboundWebhookPublic }) {
  const { showErrorToast } = useCustomToast()
  const queryClient = useQueryClient()
  const mutation = useMutation({
    mutationFn: (enabled: boolean) =>
      OutboundWebhooksService.updateOutboundWebhook({
        webhookId: webhook.id,
        requestBody: { enabled },
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: QUERY_KEY }),
    onError: createErrorHandler(showErrorToast),
  })
  return (
    <Switch
      aria-label={`${webhook.enabled ? "Disable" : "Enable"} ${webhook.name}`}
      checked={webhook.enabled}
      disabled={mutation.isPending}
      onCheckedChange={(checked) => mutation.mutate(checked)}
    />
  )
}

function TestButton({ webhook }: { webhook: OutboundWebhookPublic }) {
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const queryClient = useQueryClient()
  const mutation = useMutation({
    mutationFn: () =>
      OutboundWebhooksService.testOutboundWebhook({ webhookId: webhook.id }),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEY })
      if (result.ok) {
        showSuccessToast(
          `Test sent to “${webhook.name}”. The receiver answered ${
            result.status_code ?? "OK"
          }.`,
        )
      } else {
        showErrorToast(
          `Test to “${webhook.name}” failed${
            result.status_code ? ` (status ${result.status_code})` : ""
          }${result.error ? `: ${result.error}` : "."}`,
        )
      }
    },
    onError: createErrorHandler(showErrorToast),
  })
  return (
    <LoadingButton
      variant="ghost"
      size="sm"
      loading={mutation.isPending}
      onClick={() => mutation.mutate()}
    >
      <Send className="mr-2 h-4 w-4" />
      Send test
    </LoadingButton>
  )
}

function DeliveryStatus({ webhook }: { webhook: OutboundWebhookPublic }) {
  if (!webhook.last_delivery_at) {
    return <span className="text-sm text-muted-foreground">Never</span>
  }
  const status = webhook.last_delivery_status ?? ""
  const ok = /^2\d\d$/.test(status)
  return (
    <div className="flex flex-col items-start gap-1">
      <span className="text-sm">
        {formatDateTime(webhook.last_delivery_at)}
      </span>
      <Badge variant={ok ? "secondary" : "destructive"}>
        {status || "Unknown"}
      </Badge>
    </div>
  )
}

function WebhooksTable({ onCreateClick }: { onCreateClick: () => void }) {
  const [editTarget, setEditTarget] = useState<OutboundWebhookPublic | null>(
    null,
  )
  const [deleteTarget, setDeleteTarget] =
    useState<OutboundWebhookPublic | null>(null)
  const [rotateTarget, setRotateTarget] =
    useState<OutboundWebhookPublic | null>(null)
  const [secret, setSecret] = useState<string | null>(null)

  const { data, isLoading } = useQuery({
    queryKey: QUERY_KEY,
    queryFn: () => OutboundWebhooksService.listOutboundWebhooks(),
  })

  const columns: ColumnDef<OutboundWebhookPublic>[] = [
    {
      accessorKey: "name",
      header: "Name",
      cell: ({ row }) => <p className="font-medium">{row.original.name}</p>,
    },
    {
      id: "events",
      header: "Event",
      cell: ({ row }) => (
        <div className="flex flex-wrap gap-1">
          {row.original.event_types.map((t) => (
            <Badge key={t} variant="outline" className="text-xs">
              {eventLabel(t)}
            </Badge>
          ))}
        </div>
      ),
    },
    {
      id: "popup",
      header: "Gathering",
      cell: ({ row }) => (
        <span className="text-sm">
          {row.original.popup_id
            ? (row.original.popup_name ?? "Unknown")
            : "All popups"}
        </span>
      ),
    },
    {
      accessorKey: "url_display",
      header: "URL",
      cell: ({ row }) => (
        <span className="font-mono text-xs text-muted-foreground">
          {row.original.url_display}
        </span>
      ),
    },
    {
      accessorKey: "enabled",
      header: "Enabled",
      cell: ({ row }) => <EnabledSwitch webhook={row.original} />,
    },
    {
      id: "last_delivery",
      header: "Last delivery",
      cell: ({ row }) => <DeliveryStatus webhook={row.original} />,
    },
    {
      id: "actions",
      cell: ({ row }) => (
        <div className="flex items-center justify-end gap-1">
          <TestButton webhook={row.original} />
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                aria-label={`More actions for ${row.original.name}`}
              >
                <MoreHorizontal className="h-4 w-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={() => setEditTarget(row.original)}>
                <Pencil className="mr-2 h-4 w-4" />
                Edit
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setRotateTarget(row.original)}>
                <KeyRound className="mr-2 h-4 w-4" />
                Rotate secret
              </DropdownMenuItem>
              <DropdownMenuItem
                variant="destructive"
                onSelect={() => setDeleteTarget(row.original)}
              >
                <Trash2 className="mr-2 h-4 w-4" />
                Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      ),
    },
  ]

  if (isLoading) return <Skeleton className="h-64 w-full" />
  if (!data) return null

  return (
    <>
      <DataTable
        columns={columns}
        data={data}
        emptyState={
          <EmptyState
            icon={Webhook}
            title="No webhooks yet"
            description="Add a webhook to send paid orders to Slack or any other service."
            action={
              <Button onClick={onCreateClick}>
                <Plus className="mr-2 h-4 w-4" />
                Add webhook
              </Button>
            }
          />
        }
      />

      {editTarget && (
        <WebhookFormDialog
          webhook={editTarget}
          onClose={() => setEditTarget(null)}
        />
      )}

      {deleteTarget && (
        <DeleteDialog
          webhook={deleteTarget}
          onClose={() => setDeleteTarget(null)}
        />
      )}

      {rotateTarget && (
        <RotateDialog
          webhook={rotateTarget}
          onClose={() => setRotateTarget(null)}
          onRotated={(s) => {
            setRotateTarget(null)
            setSecret(s)
          }}
        />
      )}

      {secret && (
        <RevealSecretDialog
          secret={secret}
          title="New signing secret"
          onClose={() => setSecret(null)}
        />
      )}
    </>
  )
}

function WebhooksPage() {
  const { isAdmin } = useAuth()
  const [createOpen, setCreateOpen] = useState(false)
  const [secret, setSecret] = useState<string | null>(null)

  if (!isAdmin) {
    return null
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Webhooks</h1>
          <p className="text-muted-foreground">
            Send events from EdgeOS to Slack or any other service
          </p>
        </div>
        <Button onClick={() => setCreateOpen(true)}>
          <Plus className="mr-2 h-4 w-4" />
          Add webhook
        </Button>
      </div>

      <QueryErrorBoundary>
        <WebhooksTable onCreateClick={() => setCreateOpen(true)} />
      </QueryErrorBoundary>

      {createOpen && (
        <WebhookFormDialog
          webhook={null}
          onClose={() => setCreateOpen(false)}
          onCreated={(s) => {
            setCreateOpen(false)
            setSecret(s)
          }}
        />
      )}

      {secret && (
        <RevealSecretDialog
          secret={secret}
          title="Webhook created"
          onClose={() => setSecret(null)}
        />
      )}
    </div>
  )
}
