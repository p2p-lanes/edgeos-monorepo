import { AlertTriangle, Check, Copy } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { useCopyToClipboard } from "@/hooks/useCopyToClipboard"
import {
  looksLikeSimpleFiWebhookPublicKey,
  SIMPLEFI_WEBHOOK_PUBLIC_KEY_PLACEHOLDER,
} from "@/lib/simplefi"
import { cn } from "@/lib/utils"

interface SimpleFiWebhookPublicKeyInputProps {
  id: string
  value: string
  onChange: (value: string) => void
  disabled?: boolean
  /** An API key is set for this account, so its notifications could be checked. */
  hasApiKey: boolean
  className?: string
}

/**
 * The public half of the key SimpleFi signs notifications with. It is not a
 * secret, so it is shown in full and can be copied back out, unlike the API
 * key next to it.
 */
export function SimpleFiWebhookPublicKeyInput({
  id,
  value,
  onChange,
  disabled = false,
  hasApiKey,
  className,
}: SimpleFiWebhookPublicKeyInputProps) {
  const [copiedText, copy] = useCopyToClipboard()
  const trimmed = value.trim()
  const copied = trimmed !== "" && copiedText === trimmed
  const malformed = trimmed !== "" && !looksLikeSimpleFiWebhookPublicKey(value)

  return (
    <div className={cn("flex w-full max-w-xs flex-col gap-1", className)}>
      <div className="flex items-center gap-1">
        <Input
          id={id}
          type="text"
          spellCheck={false}
          autoComplete="off"
          placeholder={SIMPLEFI_WEBHOOK_PUBLIC_KEY_PLACEHOLDER}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          disabled={disabled}
          aria-invalid={malformed || undefined}
          className="font-mono text-xs"
        />
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          disabled={trimmed === ""}
          onClick={() => copy(trimmed)}
          aria-label="Copy public key"
        >
          {copied ? (
            <Check className="h-4 w-4" />
          ) : (
            <Copy className="h-4 w-4" />
          )}
        </Button>
      </div>
      {malformed && (
        <p className="text-xs text-destructive">
          Expected sfwhpk_ followed by 43 characters.
        </p>
      )}
      {!malformed && trimmed === "" && hasApiKey && (
        <p className="flex items-center gap-1 text-xs text-amber-600 dark:text-amber-500">
          <AlertTriangle className="h-3 w-3 shrink-0" />
          Notifications for this account are not signature-checked.
        </p>
      )}
    </div>
  )
}
