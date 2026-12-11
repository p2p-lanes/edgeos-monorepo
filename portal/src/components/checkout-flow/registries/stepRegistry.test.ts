import { describe, expect, it } from "vitest"
import type { TicketingStepPublic } from "@/client"
import { makeStep as makeBaseStep } from "@/test/factories"
import { shouldUseDynamicStep } from "./stepRegistry"

function makeStep(
  overrides: Partial<TicketingStepPublic> & { step_type: string },
): TicketingStepPublic {
  return makeBaseStep({
    sales_flow_id: "sales-flow-id",
    created_at: "2026-04-18T00:00:00Z",
    updated_at: "2026-04-18T00:00:00Z",
    ...overrides,
  } as Partial<TicketingStepPublic> & { step_type: string })
}

describe("shouldUseDynamicStep", () => {
  it("returns false for confirm step even when template_config.insurance is present", () => {
    // Regression: confirm step owns InsuranceCard internally; template_config
    // is consumed there, not via DynamicProductStep.
    const step = makeStep({
      step_type: "confirm",
      template_config: {
        insurance: {
          card_title: "Insurance",
          card_subtitle: "Change of plans coverage",
          toggle_label: "Add insurance",
          benefits: ["benefit 1"],
        },
      },
    })
    expect(shouldUseDynamicStep(step)).toBe(false)
  })

  it("returns false when step has no template_config", () => {
    expect(shouldUseDynamicStep(makeStep({ step_type: "tickets" }))).toBe(false)
  })

  it("returns true for a step with an explicit template (non-confirm)", () => {
    const step = makeStep({
      step_type: "housing",
      template: "housing-grid",
      template_config: {},
    })
    expect(shouldUseDynamicStep(step)).toBe(true)
  })

  it("returns false for confirm even with an explicit template", () => {
    // Belt-and-suspenders: confirm must never route through DynamicProductStep.
    const step = makeStep({
      step_type: "confirm",
      template: "confirm-v2",
      template_config: { foo: "bar" },
    })
    expect(shouldUseDynamicStep(step)).toBe(false)
  })
})
