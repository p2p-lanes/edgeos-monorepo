import { act, renderHook } from "@testing-library/react"
import { describe, expect, it } from "vitest"
import { makeBareProduct } from "@/test/factories"
import { usePatronSelection } from "./usePatronSelection"

describe("usePatronSelection — id-lookup against full active product list", () => {
  it("setPatronAmount resolves product with category='donations' via id from full list", () => {
    const allActiveProducts = [
      makeBareProduct({ id: "pat1", category: "donations" }),
      makeBareProduct({ id: "pat2", category: "patreon" }),
    ]
    const { result } = renderHook(() => usePatronSelection(allActiveProducts))

    act(() => {
      result.current.setPatronAmount("pat1", 50)
    })

    expect(result.current.patron).not.toBeNull()
    expect(result.current.patron!.productId).toBe("pat1")
    expect(result.current.patron!.amount).toBe(50)
  })

  it("returns without updating when productId matches no product (graceful fail)", () => {
    const allActiveProducts = [
      makeBareProduct({ id: "pat1", category: "patreon" }),
    ]
    const { result } = renderHook(() => usePatronSelection(allActiveProducts))

    act(() => {
      result.current.setPatronAmount("nonexistent-id", 100)
    })

    expect(result.current.patron).toBeNull()
  })

  it("clearPatron sets patron to null", () => {
    const allActiveProducts = [
      makeBareProduct({ id: "pat1", category: "patreon" }),
    ]
    const { result } = renderHook(() => usePatronSelection(allActiveProducts))

    act(() => {
      result.current.setPatronAmount("pat1", 30)
    })
    expect(result.current.patron).not.toBeNull()

    act(() => {
      result.current.clearPatron()
    })
    expect(result.current.patron).toBeNull()
  })

  it("marks isCustomAmount correctly", () => {
    const allActiveProducts = [
      makeBareProduct({ id: "pat1", category: "patreon" }),
    ]
    const { result } = renderHook(() => usePatronSelection(allActiveProducts))

    act(() => {
      result.current.setPatronAmount("pat1", 75, true)
    })

    expect(result.current.patron!.isCustomAmount).toBe(true)
  })
})
