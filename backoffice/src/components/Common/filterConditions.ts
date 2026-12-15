// Filter condition types and the URL helpers for them. Kept apart from the
// FilterBuilder component so route search validation can use them without
// pulling the component (and its Select/Popover dependencies) into the entry
// chunk.

export type FilterMatch = "all" | "any"

export interface FilterCondition {
  field: string
  op: string
  value: string | boolean | null
}

export const NO_VALUE_OPS = new Set(["is_empty", "not_empty"])

export const OP_LABELS: Record<string, string> = {
  eq: "is",
  neq: "is not",
  contains: "contains",
  not_contains: "doesn't contain",
  is_empty: "is empty",
  not_empty: "is not empty",
  before: "before",
  after: "after",
  gt: "greater than",
  gte: "at least",
  lt: "less than",
  lte: "at most",
}

export type FilterFieldKind = "select" | "boolean" | "date" | "text" | "number"

export interface FilterFieldDef {
  key: string
  label: string
  kind: FilterFieldKind
  ops: string[]
  options?: { value: string; label: string }[]
  /** Optional group heading; ungrouped fields render first. */
  group?: string
}

export const EMPTYABLE_TEXT_OPS = ["eq", "neq", "is_empty", "not_empty"]
export const FULL_TEXT_OPS = [
  "eq",
  "neq",
  "contains",
  "not_contains",
  "is_empty",
  "not_empty",
]

export function isCompleteCondition(condition: FilterCondition): boolean {
  if (NO_VALUE_OPS.has(condition.op)) return true
  return condition.value !== null && condition.value !== ""
}

/** Keeps only well-shaped conditions coming from the URL. */
export function sanitizeFilterConditions(raw: unknown): FilterCondition[] {
  if (!Array.isArray(raw)) return []
  const conditions: FilterCondition[] = []
  for (const item of raw) {
    if (!item || typeof item !== "object") continue
    const { field, op, value } = item as Record<string, unknown>
    if (typeof field !== "string" || !field) continue
    if (typeof op !== "string" || !(op in OP_LABELS)) continue
    conditions.push({
      field,
      op,
      value:
        typeof value === "string" || typeof value === "boolean" ? value : null,
    })
  }
  return conditions
}
