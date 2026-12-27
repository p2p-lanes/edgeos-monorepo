import { describe, expect, it } from "vitest"
import { type CartLine, EMPTY_CART } from "@/hooks/useCartApi"
import { summarizeCart } from "./cart-summary"

const unassigned = { kind: "unassigned" } as const

const product = (step_type: string | null, quantity: number): CartLine => ({
  kind: "product",
  product_id: `${step_type}-product`,
  quantity,
  price: null,
  step_type,
  assignment: unassigned,
})

const summarize = (lines: CartLine[]) => summarizeCart({ ...EMPTY_CART, lines })

describe("summarizeCart", () => {
  it("is empty for an empty cart", () => {
    expect(summarize([])).toEqual({
      passes: 0,
      merch: 0,
      otherItems: 0,
      hasHousing: false,
      hasPatron: false,
      itemCount: 0,
    })
  })

  it("counts product quantities, not lines", () => {
    const summary = summarize([product("tickets", 2), product("merch", 3)])

    expect(summary).toMatchObject({ passes: 2, merch: 3, itemCount: 5 })
  })

  it("counts products from unlabelled steps as generic items", () => {
    const summary = summarize([product("lunch", 2), product(null, 1)])

    expect(summary).toMatchObject({ passes: 0, otherItems: 3, itemCount: 3 })
  })

  it("counts housing, patron and meal plan lines once each", () => {
    const summary = summarize([
      {
        kind: "accommodation",
        accommodation_id: "room-1",
        check_in: "2027-01-01",
        check_out: "2027-01-03",
        guest_count: 2,
        guests: [],
        step_type: "housing",
        assignment: unassigned,
      },
      {
        kind: "custom_amount",
        product_id: "patron-1",
        amount: 100,
        is_custom_amount: true,
        step_type: "patron",
        assignment: unassigned,
      },
      {
        kind: "meal_plan",
        product_id: "meals-1",
        daily_choices: null,
        dietary_restriction: null,
        special_request: null,
        step_type: "meals",
        assignment: unassigned,
      },
    ])

    expect(summary).toMatchObject({
      hasHousing: true,
      hasPatron: true,
      otherItems: 1,
      itemCount: 3,
    })
  })
})
