/**
 * Shared test data factories. Not collected as tests (vitest only picks up
 * `*.test.ts(x)`). Every factory spreads `overrides` last, so a test can
 * replace any default, including setting it to `null` or `undefined`.
 */
import type { TicketingStepPublic } from "@/client"
import type { AttendeePassState } from "@/types/Attendee"
import type { ProductsPass } from "@/types/Products"

/** A complete, active, single-quantity weekly ticket priced at 100. */
export function makeProduct(
  overrides: Partial<ProductsPass> = {},
): ProductsPass {
  return {
    id: "product-1",
    tenant_id: "tenant-1",
    name: "Product",
    slug: "product",
    popup_id: "popup-1",
    attendee_category_id: null,
    category: "ticket",
    duration_type: "week",
    is_active: true,
    price: 100,
    max_per_order: 1,
    compare_price: null,
    ...overrides,
  } as ProductsPass
}

/**
 * A minimal product carrying only the fields the checkout step hooks read
 * (no popup, tenant, duration or per-order limit). `id` doubles as the name.
 */
export function makeBareProduct(
  overrides: Partial<ProductsPass> & { id: string; category: string },
): ProductsPass {
  return {
    name: overrides.id,
    is_active: true,
    price: 10,
    compare_price: null,
    max_quantity: null,
    ...overrides,
  } as unknown as ProductsPass
}

/** An attendee in the "main" category; `id` doubles as name and email user. */
export function makeAttendee(
  id: string,
  products: ProductsPass[],
  overrides: Partial<AttendeePassState> = {},
): AttendeePassState {
  return {
    id,
    tenant_id: "tenant-1",
    popup_id: "popup-1",
    human_id: "human-1",
    application_id: null,
    name: id,
    category: "main",
    category_id: null,
    email: `${id}@example.com`,
    gender: null,
    poap_url: null,
    created_at: null,
    updated_at: null,
    products,
    ...overrides,
  }
}

/** An enabled, untemplated ticketing step; `step_type` doubles as id and title. */
export function makeStep(
  overrides: Partial<TicketingStepPublic> & { step_type: string },
): TicketingStepPublic {
  return {
    id: overrides.step_type,
    popup_id: "popup-id",
    tenant_id: "tenant-id",
    title: overrides.step_type,
    description: null,
    order: 0,
    is_enabled: true,
    protected: false,
    product_category: null,
    template: null,
    template_config: null,
    watermark: null,
    show_title: true,
    show_watermark: true,
    ...overrides,
  } as TicketingStepPublic
}
