import type { AuditLogPublic } from "@/client"

function asString(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined
}

/** Render a `[{product_name, quantity}]` details list as "2x A, 1x B". */
function formatProductList(value: unknown): string {
  const products = Array.isArray(value) ? value : []
  return products
    .map((p) => {
      const item = p as Record<string, unknown>
      const qty = typeof item.quantity === "number" ? item.quantity : 1
      return `${qty}x ${asString(item.product_name) ?? "ticket"}`
    })
    .join(", ")
}

/** Display name for whoever performed the action. */
export function actorLabel(log: AuditLogPublic): string {
  return log.actor_name ?? log.actor_email ?? "Unknown"
}

const EVENT_ACTION_VERBS: Record<string, string> = {
  "event.created": "Created event",
  "event.updated": "Updated event",
  "event.deleted": "Deleted event",
  "event.cancelled": "Cancelled event",
  "event.approved": "Approved event",
  "event.rejected": "Rejected event",
  "event.recurrence_set": "Set recurrence",
  "event.occurrence_detached": "Detached occurrence",
  "event.occurrence_skipped": "Skipped occurrence",
  "event.invitation_added": "Added invitation",
  "event.invitation_removed": "Removed invitation",
  "event.hidden": "Hid event",
  "event.unhidden": "Unhid event",
}

const FORM_ACTION_VERBS: Record<string, string> = {
  "form_section.created": "Created form section",
  "form_section.updated": "Updated form section",
  "form_section.deleted": "Deleted form section",
  "form_section.delete_rejected": "Attempted to delete protected section",
  "form_field.section_changed": "Changed form field section",
  "form.copied_to_flow": "Replaced form in sales flow",
  "sales_flow.deleted": "Deleted sales flow and its form",
  "popup.deleted": "Deleted popup and its form",
}

const ACCESS_ACTION_VERBS: Record<string, string> = {
  "user.created": "Created user",
  "user.updated": "Updated user",
  "user.deleted": "Deleted user",
  "admin_api_key.created": "Created backoffice API key",
  "admin_api_key.revoked": "Revoked backoffice API key",
  "api_key.created": "Created API key",
  "api_key.revoked": "Revoked API key",
  "publishable_key.created": "Created publishable key",
  "publishable_key.revoked": "Revoked publishable key",
  "third_party_app.created": "Created third-party app",
  "third_party_app.updated": "Updated third-party app",
  "third_party_app.key_rotated": "Rotated key of third-party app",
  "third_party_app.revoked": "Revoked third-party app",
  "tenant_credentials.viewed": "Viewed database credentials",
  "tenant_credentials.revoked": "Revoked database credentials",
}

/** Old/new value of one field in a `{changes: {field: {old, new}}}` detail. */
function changedField(
  details: Record<string, unknown>,
  field: string,
): { old?: string; new?: string } {
  const changes = (
    details.changes && typeof details.changes === "object"
      ? details.changes
      : {}
  ) as Record<string, unknown>
  const change = (changes[field] ?? {}) as Record<string, unknown>
  return { old: asString(change.old), new: asString(change.new) }
}

/**
 * Render a readable English sentence for an audit entry from its action +
 * structured details. Falls back to the raw action for unknown event types so
 * new backend events still show something before the frontend is updated.
 */
export function describeAuditAction(log: AuditLogPublic): string {
  const d = (log.details ?? {}) as Record<string, unknown>

  switch (log.action) {
    case "ticket.swap":
      return `Changed ticket from "${asString(d.old_product_name) ?? "unknown"}" to "${asString(d.new_product_name) ?? "unknown"}"`
    case "ticket.add": {
      const names = formatProductList(d.products)
      return names ? `Added ${names}` : "Added tickets"
    }
    case "ticket.remove":
      return `Removed ticket "${asString(d.product_name) ?? "unknown"}"`
    case "payment.approval_needs_review":
      return `Payment approved by ${asString(d.provider) ?? "the provider"} after it was ${asString(d.payment_status) ?? "closed"}: needs review`
    case "payment.cancelled_by_provider":
      return `Installment plan cancelled by ${asString(d.provider) ?? "the provider"}`
    case "payment.expired_by_provider":
      return `Payment expired by ${asString(d.provider) ?? "the provider"}`
    case "payment.plan_expired_needs_review":
      return `Installment plan expired by ${asString(d.provider) ?? "the provider"} after it was approved: needs review`
    case "user.role_changed": {
      const role = changedField(d, "role")
      const who = log.entity_label ? ` of "${log.entity_label}"` : ""
      return `Changed role${who} from ${role.old ?? "unknown"} to ${role.new ?? "unknown"}`
    }
    case "api_key.bulk_revoked": {
      const count = typeof d.count === "number" ? d.count : 0
      const who = log.entity_label ? ` of "${log.entity_label}"` : ""
      const reason = d.reason === "red_flag" ? " (red flag)" : ""
      return `Revoked ${count} API key${count === 1 ? "" : "s"}${who}${reason}`
    }
    case "ticket.grant": {
      const names = formatProductList(d.products)
      return names ? `Granted ${names}` : "Granted tickets"
    }
    default: {
      const eventVerb =
        EVENT_ACTION_VERBS[log.action] ??
        FORM_ACTION_VERBS[log.action] ??
        ACCESS_ACTION_VERBS[log.action]
      if (eventVerb) {
        const title = log.entity_label ? ` "${log.entity_label}"` : ""
        // For updates, summarize how much changed (the full diff is in the
        // expandable row) — one field by name, several as a bounded count so
        // the column never grows unbounded.
        if (log.action === "event.updated") {
          const changes = (
            d.changes && typeof d.changes === "object" ? d.changes : {}
          ) as Record<string, unknown>
          // Collapse a "*_id" change into its readable "*_name" twin.
          const fields = Object.keys(changes).filter(
            (k) =>
              !(k.endsWith("_id") && k.replace(/_id$/, "_name") in changes),
          )
          if (fields.length === 1) return `${eventVerb}${title} (${fields[0]})`
          if (fields.length > 1) {
            return `${eventVerb}${title} (${fields.length} fields)`
          }
        }
        return `${eventVerb}${title}`
      }
      return log.action
    }
  }
}

/** Known action values for the global feed filter dropdown. */
export const AUDIT_ACTION_OPTIONS: { value: string; label: string }[] = [
  { value: "ticket.swap", label: "Ticket changed" },
  { value: "ticket.add", label: "Ticket added" },
  { value: "ticket.remove", label: "Ticket removed" },
  { value: "ticket.grant", label: "Ticket granted" },
  { value: "event.created", label: "Event created" },
  { value: "event.updated", label: "Event updated" },
  { value: "event.deleted", label: "Event deleted" },
  { value: "event.cancelled", label: "Event cancelled" },
  { value: "event.approved", label: "Event approved" },
  { value: "event.rejected", label: "Event rejected" },
  { value: "form_section.created", label: "Form section created" },
  { value: "form_section.updated", label: "Form section updated" },
  { value: "form_section.deleted", label: "Form section deleted" },
  {
    value: "form_section.delete_rejected",
    label: "Protected section delete attempted",
  },
  { value: "form_field.section_changed", label: "Form field section changed" },
  { value: "form.copied_to_flow", label: "Form copied to sales flow" },
  { value: "sales_flow.deleted", label: "Sales flow deleted" },
  { value: "popup.deleted", label: "Popup deleted" },
  {
    value: "payment.approval_needs_review",
    label: "Late payment approval (needs review)",
  },
  {
    value: "payment.cancelled_by_provider",
    label: "Payment cancelled by provider",
  },
  {
    value: "payment.expired_by_provider",
    label: "Payment expired by provider",
  },
  {
    value: "payment.plan_expired_needs_review",
    label: "Approved plan expired by provider (needs review)",
  },
  { value: "user.created", label: "User created" },
  { value: "user.role_changed", label: "User role changed" },
  { value: "user.updated", label: "User updated" },
  { value: "user.deleted", label: "User deleted" },
  { value: "admin_api_key.created", label: "Backoffice API key created" },
  { value: "admin_api_key.revoked", label: "Backoffice API key revoked" },
  { value: "api_key.created", label: "API key created" },
  { value: "api_key.revoked", label: "API key revoked" },
  { value: "api_key.bulk_revoked", label: "All API keys of a person revoked" },
  { value: "publishable_key.created", label: "Publishable key created" },
  { value: "publishable_key.revoked", label: "Publishable key revoked" },
  { value: "third_party_app.created", label: "Third-party app created" },
  { value: "third_party_app.updated", label: "Third-party app updated" },
  {
    value: "third_party_app.key_rotated",
    label: "Third-party app key rotated",
  },
  { value: "third_party_app.revoked", label: "Third-party app revoked" },
  {
    value: "tenant_credentials.viewed",
    label: "Database credentials viewed",
  },
  {
    value: "tenant_credentials.revoked",
    label: "Database credentials revoked",
  },
]
