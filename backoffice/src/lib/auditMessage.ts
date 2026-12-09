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
    case "ticket.grant": {
      const names = formatProductList(d.products)
      return names ? `Granted ${names}` : "Granted tickets"
    }
    default: {
      const eventVerb =
        EVENT_ACTION_VERBS[log.action] ?? FORM_ACTION_VERBS[log.action]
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
]
