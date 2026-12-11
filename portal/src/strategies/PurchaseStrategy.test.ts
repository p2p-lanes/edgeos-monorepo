import { describe, expect, it } from "vitest"
import { CHECKOUT_MODE } from "@/checkout/popupCheckoutPolicy"
import { getPurchaseStrategy } from "@/strategies/PurchaseStrategy"
import { makeProduct } from "@/test/factories"

describe("getPurchaseStrategy — ticket-scoped monthly inheritance", () => {
  it("non-ticket (housing) with duration_type=week is NOT marked purchased via month inheritance", () => {
    const strategy = getPurchaseStrategy(CHECKOUT_MODE.PASS_SYSTEM)
    // Simulate: attendee has a month-duration ticket purchased, but we're checking a housing product
    const housingWeek = makeProduct({
      id: "housing-week",
      category: "housing",
      duration_type: "week",
    })
    const monthTicketPurchased = makeProduct({
      id: "month-ticket",
      category: "ticket",
      duration_type: "month",
      purchased: true,
    })
    const result = strategy.applyPurchaseRules(
      [housingWeek],
      [monthTicketPurchased],
    )
    expect(result[0]?.purchased).toBe(false)
  })

  it("ticket week product IS marked purchased via month inheritance in pass_system", () => {
    const strategy = getPurchaseStrategy(CHECKOUT_MODE.PASS_SYSTEM)
    const weekTicket = makeProduct({
      id: "week-ticket",
      category: "ticket",
      duration_type: "week",
    })
    const monthTicketPurchased = makeProduct({
      id: "month-ticket",
      category: "ticket",
      duration_type: "month",
      purchased: true,
    })
    const result = strategy.applyPurchaseRules(
      [weekTicket],
      [monthTicketPurchased],
    )
    expect(result[0]?.purchased).toBe(true)
  })

  it("does not inherit monthly ownership in simple_quantity", () => {
    const strategy = getPurchaseStrategy(CHECKOUT_MODE.SIMPLE_QUANTITY)
    const weekTicket = makeProduct({
      id: "week-ticket",
      duration_type: "week",
    })
    const monthTicketPurchased = makeProduct({
      id: "month-ticket",
      duration_type: "month",
      purchased: true,
    })
    const result = strategy.applyPurchaseRules(
      [weekTicket],
      [monthTicketPurchased],
    )
    expect(result[0]?.purchased).toBe(false)
  })
})
