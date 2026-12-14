import { useQuery } from "@tanstack/react-query"
import { AlertTriangle, Check, CheckCircle2, Copy, Loader2 } from "lucide-react"
import { useEffect, useState } from "react"
import { ApiError, SimplefiService } from "@/client"
import { Button } from "@/components/ui/button"
import { useCopyToClipboard } from "@/hooks/useCopyToClipboard"
import { normalizeSimpleFiApiKey } from "@/lib/simplefi"
import { cn } from "@/lib/utils"

const LOOKUP_DELAY_MS = 500

export interface SavedSimpleFiAccount {
  /** The stored API key, when the form loads it. Sales flows never do. */
  apiKey?: string | null
  merchantName?: string | null
  webhookPublicKey?: string | null
}

interface SimpleFiAccountStatusProps {
  /** What is typed in the API key field right now. */
  draftApiKey: string
  saved: SavedSimpleFiAccount
  className?: string
}

function useDebounced<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs)
    return () => clearTimeout(timer)
  }, [value, delayMs])
  return debounced
}

function lookupErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 422) {
    return "SimpleFi rejected this API key."
  }
  return "Could not reach SimpleFi to check this key. It is checked again on save."
}

/**
 * Which SimpleFi merchant an API key pays out to, and the public key its
 * notifications are signed with. Both come from SimpleFi: the saved ones
 * from the last save, a key being typed from a lookup.
 */
export function SimpleFiAccountStatus({
  draftApiKey,
  saved,
  className,
}: SimpleFiAccountStatusProps) {
  const draft = normalizeSimpleFiApiKey(draftApiKey)
  const savedKey = saved.apiKey ? normalizeSimpleFiApiKey(saved.apiKey) : ""
  const hasSavedAccount = Boolean(saved.merchantName)
  // An empty draft on a form that never loads the key means "keep the stored
  // one"; on a form that does, it means the key is being removed.
  const keepsSavedKey =
    saved.apiKey === undefined
      ? draft === ""
      : draft !== "" && draft === savedKey
  const showSaved = keepsSavedKey && hasSavedAccount
  const lookupKey = useDebounced(
    !showSaved && draft !== "" ? draft : "",
    LOOKUP_DELAY_MS,
  )

  const lookup = useQuery({
    queryKey: ["simplefi", "account-lookup", lookupKey],
    queryFn: () =>
      SimplefiService.lookupAccount({ requestBody: { api_key: lookupKey } }),
    enabled: lookupKey !== "",
    retry: false,
    staleTime: 5 * 60 * 1000,
  })

  if (showSaved) {
    return (
      <AccountDetails
        merchantName={saved.merchantName as string}
        webhookPublicKey={saved.webhookPublicKey ?? null}
        className={className}
      />
    )
  }
  if (draft === "") return null
  if (lookupKey !== draft || lookup.isFetching) {
    return (
      <p
        className={cn(
          "flex items-center gap-1 text-xs text-muted-foreground",
          className,
        )}
      >
        <Loader2 className="h-3 w-3 animate-spin" />
        Checking with SimpleFi…
      </p>
    )
  }
  if (lookup.isError) {
    return (
      <p
        className={cn(
          "flex items-center gap-1 text-xs text-destructive",
          className,
        )}
      >
        <AlertTriangle className="h-3 w-3 shrink-0" />
        {lookupErrorMessage(lookup.error)}
      </p>
    )
  }
  if (lookup.data) {
    return (
      <AccountDetails
        merchantName={lookup.data.merchant_name}
        webhookPublicKey={lookup.data.webhook_public_key}
        className={className}
      />
    )
  }
  return null
}

function AccountDetails({
  merchantName,
  webhookPublicKey,
  className,
}: {
  merchantName: string
  webhookPublicKey: string | null
  className?: string
}) {
  const [copiedText, copy] = useCopyToClipboard()
  const copied = webhookPublicKey !== null && copiedText === webhookPublicKey

  return (
    <div className={cn("flex flex-col gap-0.5 text-xs", className)}>
      <p className="flex items-center gap-1">
        <CheckCircle2 className="h-3 w-3 shrink-0 text-emerald-600 dark:text-emerald-500" />
        <span className="text-muted-foreground">SimpleFi account:</span>
        <span className="font-medium">{merchantName}</span>
      </p>
      {webhookPublicKey && (
        <p className="flex items-center gap-1 text-muted-foreground">
          <span className="shrink-0">Webhook public key:</span>
          <code
            className="max-w-40 truncate font-mono"
            title={webhookPublicKey}
          >
            {webhookPublicKey}
          </code>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={() => copy(webhookPublicKey)}
            aria-label="Copy webhook public key"
          >
            {copied ? (
              <Check className="h-3 w-3" />
            ) : (
              <Copy className="h-3 w-3" />
            )}
          </Button>
        </p>
      )}
    </div>
  )
}
