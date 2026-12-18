import { describe, expect, it } from "vitest"

import type { TicketingStepPublic } from "@/client"
import {
  confirmLastViolationMessage,
  findStepAfterConfirm,
  insertBeforeConfirm,
  planStepMove,
  sortSteps,
} from "./stepOrder"

function step(
  id: string,
  order: number,
  overrides: Partial<TicketingStepPublic> = {},
): TicketingStepPublic {
  return {
    id,
    tenant_id: "tenant-1",
    popup_id: "popup-1",
    sales_flow_id: "flow-1",
    step_type: "tickets",
    title: id,
    order,
    is_enabled: true,
    protected: false,
    template: "ticket-select",
    ...overrides,
  }
}

const confirm = (id: string, order: number) =>
  step(id, order, { step_type: "confirm", template: null, protected: true })
const faqs = (id: string, order: number) =>
  step(id, order, { step_type: "faqs", template: "faqs" })

describe("sortSteps", () => {
  it("puts a step sharing confirm's order before confirm", () => {
    const sorted = sortSteps([confirm("c", 2), step("new", 2), step("a", 0)])
    expect(sorted.map((s) => s.id)).toEqual(["a", "new", "c"])
  })

  it("breaks remaining ties by id", () => {
    const sorted = sortSteps([step("b", 1), step("a", 1)])
    expect(sorted.map((s) => s.id)).toEqual(["a", "b"])
  })
})

describe("findStepAfterConfirm", () => {
  it("is null when confirm is last", () => {
    expect(
      findStepAfterConfirm([step("t", 0), faqs("f", 1), confirm("c", 2)]),
    ).toBeNull()
  })

  it("is null without a confirm step", () => {
    expect(findStepAfterConfirm([step("t", 0)])).toBeNull()
  })

  it("reports the first step after confirm, informational or disabled too", () => {
    const hidden = faqs("hidden", 2)
    hidden.is_enabled = false
    expect(findStepAfterConfirm([confirm("c", 0), hidden, step("t", 3)])).toBe(
      hidden,
    )
  })

  it("anchors on the first confirm and ignores a later one", () => {
    expect(
      findStepAfterConfirm([confirm("c1", 0), confirm("c2", 1)]),
    ).toBeNull()
  })
})

describe("confirmLastViolationMessage", () => {
  it("is the backend's sentence", () => {
    expect(confirmLastViolationMessage({ title: "FAQs" })).toBe(
      "Review & Confirm must be the last step. " +
        "Move 'FAQs' before Review & Confirm.",
    )
  })
})

describe("planStepMove", () => {
  const steps = [step("tickets", 0), faqs("faqs", 1), confirm("confirm", 2)]
  const ids = steps.map((s) => s.id)

  it("places a step dropped on confirm right before it", () => {
    expect(planStepMove(ids, steps, "tickets", "confirm")).toEqual({
      kind: "valid",
      orderedIds: ["faqs", "tickets", "confirm"],
    })
  })

  it("is a no-op when the step is already right before confirm", () => {
    expect(planStepMove(ids, steps, "faqs", "confirm")).toEqual({
      kind: "noop",
    })
  })

  it("never moves confirm itself", () => {
    expect(planStepMove(ids, steps, "confirm", "tickets")).toEqual({
      kind: "noop",
    })
  })

  it("accepts a move among the steps before confirm", () => {
    expect(planStepMove(ids, steps, "faqs", "tickets")).toEqual({
      kind: "valid",
      orderedIds: ["faqs", "tickets", "confirm"],
    })
  })

  it("refuses a move that leaves an older step after confirm", () => {
    const legacy = [
      step("a", 0),
      step("b", 1),
      confirm("confirm", 2),
      faqs("faqs", 3),
    ]
    expect(
      planStepMove(
        legacy.map((s) => s.id),
        legacy,
        "b",
        "a",
      ),
    ).toEqual({
      kind: "invalid",
      message: confirmLastViolationMessage({ title: "faqs" }),
    })
  })

  it("pulls a step after confirm back before it when that step is moved", () => {
    const legacy = [step("a", 0), confirm("confirm", 1), faqs("faqs", 2)]
    expect(
      planStepMove(
        legacy.map((s) => s.id),
        legacy,
        "faqs",
        "a",
      ),
    ).toEqual({ kind: "valid", orderedIds: ["faqs", "a", "confirm"] })
  })

  it("is a no-op when dropped on itself or an unknown id", () => {
    expect(planStepMove(ids, steps, "faqs", "faqs")).toEqual({ kind: "noop" })
    expect(planStepMove(ids, steps, "faqs", "nope")).toEqual({ kind: "noop" })
  })
})

describe("insertBeforeConfirm", () => {
  it("places the new id right before confirm", () => {
    const ordered = [
      step("a", 0),
      faqs("f", 1),
      step("new", 2),
      confirm("c", 2),
    ]
    expect(insertBeforeConfirm(sortSteps(ordered), "new")).toEqual([
      "a",
      "f",
      "new",
      "c",
    ])
  })

  it("appends when there is no confirm step", () => {
    expect(insertBeforeConfirm([step("a", 0)], "new")).toEqual(["a", "new"])
  })
})
