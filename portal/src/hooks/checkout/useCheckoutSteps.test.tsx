import { renderHook } from "@testing-library/react"
import { describe, expect, it } from "vitest"
import { makeBareProduct, makeStep } from "@/test/factories"
import type { ProductsPass } from "@/types/Products"
import { useCheckoutSteps } from "./useCheckoutSteps"

describe("useCheckoutSteps", () => {
  it("includes all configured known steps in availableSteps", () => {
    const configuredSteps = [
      makeStep({ step_type: "tickets", order: 0 }),
      makeStep({ step_type: "confirm", order: 1 }),
    ]
    const productsByStepId = new Map<string, ProductsPass[]>([
      ["tickets", []],
      ["confirm", []],
    ])

    const { result } = renderHook(() =>
      useCheckoutSteps({
        initialStep: "passes",
        configuredSteps,
        productsByStepId,
        selectedPassesCount: 1,
        dynamicItemsCount: 0,
        isEditing: false,
      }),
    )

    expect(result.current.availableSteps).toEqual(["passes", "confirm"])
  })

  it("keeps housing step when resolver entry has products", () => {
    const configuredSteps = [
      makeStep({ step_type: "tickets", order: 0 }),
      makeStep({
        id: "housing",
        step_type: "housing",
        order: 1,
        product_category: "housing",
        template: "housing-date",
      }),
      makeStep({ step_type: "confirm", order: 2 }),
    ]
    const productsByStepId = new Map<string, ProductsPass[]>([
      ["tickets", []],
      [
        "housing",
        [
          makeBareProduct({ id: "h1", category: "housing" }),
          makeBareProduct({ id: "h2", category: "housing" }),
        ],
      ],
      ["confirm", []],
    ])

    const { result } = renderHook(() =>
      useCheckoutSteps({
        initialStep: "passes",
        configuredSteps,
        productsByStepId,
        selectedPassesCount: 1,
        dynamicItemsCount: 0,
        isEditing: false,
      }),
    )

    expect(result.current.availableSteps).toEqual([
      "passes",
      "housing",
      "confirm",
    ])
  })

  it("excludes housing and merch when resolver entries are empty", () => {
    const configuredSteps = [
      makeStep({ step_type: "tickets", order: 0 }),
      makeStep({
        id: "housing",
        step_type: "housing",
        order: 1,
        product_category: "housing",
        template: "housing-date",
      }),
      makeStep({
        id: "merch",
        step_type: "merch",
        order: 2,
        product_category: "merch",
        template: "merch-image",
      }),
      makeStep({ step_type: "confirm", order: 3 }),
    ]
    const productsByStepId = new Map<string, ProductsPass[]>([
      ["tickets", []],
      ["housing", []],
      ["merch", []],
      ["confirm", []],
    ])

    const { result } = renderHook(() =>
      useCheckoutSteps({
        initialStep: "passes",
        configuredSteps,
        productsByStepId,
        selectedPassesCount: 1,
        dynamicItemsCount: 0,
        isEditing: false,
      }),
    )

    // housing and merch filtered because resolver entries are empty
    expect(result.current.availableSteps).toEqual(["passes", "confirm"])
  })

  it("keeps accommodation booking visible without catalog products", () => {
    const accommodation = makeStep({
      id: "stay",
      step_type: "accommodation",
      order: 0,
      template: "accommodation-booking",
    })
    const configuredSteps = [
      accommodation,
      makeStep({ step_type: "confirm", order: 1 }),
    ]
    const productsByStepId = new Map<string, ProductsPass[]>([
      ["stay", []],
      ["confirm", []],
    ])

    const { result } = renderHook(() =>
      useCheckoutSteps({
        initialStep: "accommodation",
        configuredSteps,
        productsByStepId,
        selectedPassesCount: 0,
        dynamicItemsCount: 0,
        productIndependentItemsCount: 1,
        isEditing: false,
      }),
    )

    expect(result.current.availableSteps).toEqual(["accommodation", "confirm"])
    expect(result.current.canProceedToStep("confirm")).toBe(true)
  })
})
