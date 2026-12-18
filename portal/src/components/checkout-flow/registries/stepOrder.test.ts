import { describe, expect, it } from "vitest"
import type { TicketingStepPublic } from "@/client"
import { makeStep } from "@/test/factories"
import { normalizeConfirmStepOrder } from "./stepOrder"

const step = (
  id: string,
  step_type: string,
  template: string | null = null,
): TicketingStepPublic => makeStep({ id, step_type, template })

const ids = (steps: TicketingStepPublic[]) => steps.map((s) => s.id)

describe("normalizeConfirmStepOrder", () => {
  it("returns the same array when confirm is already last", () => {
    const steps = [
      step("hero", "hero", "hero"),
      step("tickets", "tickets"),
      step("buyer", "buyer"),
      step("confirm", "confirm"),
    ]
    expect(normalizeConfirmStepOrder(steps)).toBe(steps)
  })

  it("returns the same array when there is no confirm step", () => {
    const steps = [step("tickets", "tickets"), step("merch", "merch")]
    expect(normalizeConfirmStepOrder(steps)).toBe(steps)
  })

  it("returns the same (empty) array when there are no steps", () => {
    const steps: TicketingStepPublic[] = []
    expect(normalizeConfirmStepOrder(steps)).toBe(steps)
  })

  it("moves confirm to the end past content and purchase steps, keeping their order", () => {
    const steps = [
      step("tickets", "tickets"),
      step("confirm", "confirm"),
      step("gallery", "gallery", "image-gallery"),
      step("merch", "merch", "merch-image"),
      step("faqs", "faqs", "faqs"),
      step("housing", "housing", "accommodation-booking"),
    ]
    expect(ids(normalizeConfirmStepOrder(steps))).toEqual([
      "tickets",
      "gallery",
      "merch",
      "faqs",
      "housing",
      "confirm",
    ])
  })

  it("moves every confirm step to the end, so nothing follows any of them", () => {
    const steps = [
      step("confirm", "confirm"),
      step("tickets", "tickets"),
      step("confirm-2", "confirm"),
      step("merch", "merch", "merch-image"),
    ]
    expect(ids(normalizeConfirmStepOrder(steps))).toEqual([
      "tickets",
      "merch",
      "confirm",
      "confirm-2",
    ])
  })

  it("returns the same array when only confirm steps close the list", () => {
    const steps = [
      step("tickets", "tickets"),
      step("confirm", "confirm"),
      step("confirm-2", "confirm"),
    ]
    expect(normalizeConfirmStepOrder(steps)).toBe(steps)
  })

  it("does not mutate its input", () => {
    const steps = [step("confirm", "confirm"), step("merch", "merch")]
    normalizeConfirmStepOrder(steps)
    expect(ids(steps)).toEqual(["confirm", "merch"])
  })
})
