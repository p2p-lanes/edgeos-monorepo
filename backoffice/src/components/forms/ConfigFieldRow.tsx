import { SimpleFiWebhookPublicKeyInput } from "@/components/forms/SimpleFiWebhookPublicKeyInput"
import { Input } from "@/components/ui/input"
import { PasswordInput } from "@/components/ui/password-input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"

export type ConfigFieldKind =
  | "boolean"
  | "number"
  | "currency"
  | "percentage"
  | "text"
  | "secret"
  | "public_key"
  | "select"
  | "date"

interface ConfigFieldRowProps {
  fieldKey: string
  label: string
  description?: string
  kind: ConfigFieldKind
  options?: { value: string; label: string }[]
  value: string
  onValueChange: (value: string) => void
  readOnly?: boolean
  /** Effective popup default for a pricing field. */
  inheritedValue?: string
  /** Whether a secret is already stored. Its value is never loaded. */
  isConfigured?: boolean
  /** For a public key: whether the account it belongs to has an API key. */
  hasApiKey?: boolean
}

/**
 * A plain setting on a sales flow.
 *
 * Pricing fields inherit popup defaults when blank. An explicit value,
 * including zero, overrides that default. Other settings remain flow-owned.
 */
export function ConfigFieldRow({
  fieldKey,
  label,
  description,
  kind,
  options,
  value,
  onValueChange,
  readOnly = false,
  isConfigured = false,
  hasApiKey = false,
  inheritedValue,
}: ConfigFieldRowProps) {
  const controlId = `flow-config-${fieldKey}`

  return (
    <div className="flex items-center justify-between gap-4 py-3">
      <div className="min-w-0 flex-1">
        <label htmlFor={controlId} className="text-sm font-medium">
          {label}
        </label>
        {kind === "percentage" && (
          <p className="text-xs text-muted-foreground">
            Popup: {inheritedValue ?? "0"}%.{" "}
            {value === "" ? "Inherited" : "Overridden"}
          </p>
        )}
        {description && (
          <p className="text-xs text-muted-foreground">{description}</p>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {kind === "boolean" && (
          <Switch
            id={controlId}
            checked={value === "true"}
            onCheckedChange={(checked) => onValueChange(String(checked))}
            disabled={readOnly}
          />
        )}
        {(kind === "number" ||
          kind === "currency" ||
          kind === "percentage") && (
          <Input
            id={controlId}
            type="number"
            step={kind === "number" ? "1" : "0.01"}
            min={kind === "percentage" ? -99 : undefined}
            max={kind === "percentage" ? 100 : undefined}
            placeholder={
              kind === "percentage"
                ? `Inherit ${inheritedValue ?? "0"}%`
                : undefined
            }
            value={value}
            onChange={(e) => onValueChange(e.target.value)}
            disabled={readOnly}
            className={kind === "percentage" ? "w-36 text-sm" : "w-28 text-sm"}
          />
        )}
        {kind === "percentage" && value !== "" && !readOnly && (
          <button
            type="button"
            className="text-xs underline"
            onClick={() => onValueChange("")}
          >
            Use popup value
          </button>
        )}
        {kind === "date" && (
          <Input
            id={controlId}
            type="date"
            value={value ? value.slice(0, 10) : ""}
            onChange={(e) => onValueChange(e.target.value)}
            disabled={readOnly}
            className="w-44 text-sm"
          />
        )}
        {kind === "text" && (
          <Input
            id={controlId}
            type="text"
            value={value}
            onChange={(e) => onValueChange(e.target.value)}
            disabled={readOnly}
            className="w-56 text-sm"
          />
        )}
        {kind === "secret" && (
          <PasswordInput
            id={controlId}
            value={value}
            onChange={(e) => onValueChange(e.target.value)}
            disabled={readOnly}
            autoComplete="new-password"
            placeholder={isConfigured ? "Set. Type to replace" : "Not set"}
            className="w-56 text-sm"
          />
        )}
        {kind === "public_key" && (
          <SimpleFiWebhookPublicKeyInput
            id={controlId}
            value={value}
            onChange={onValueChange}
            disabled={readOnly}
            hasApiKey={hasApiKey}
            className="w-72"
          />
        )}
        {kind === "select" && (
          <Select
            value={value}
            onValueChange={onValueChange}
            disabled={readOnly}
          >
            <SelectTrigger id={controlId} className="w-48 text-sm" size="sm">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {options?.map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  {option.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </div>
    </div>
  )
}
