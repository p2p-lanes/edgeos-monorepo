import { act, renderHook } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CheckoutService } from "@/client"
import type { ProductsPass } from "@/types/Products"

vi.mock("@/client", () => ({
  CheckoutService: {
    restoreFlowCart: vi.fn(),
    upsertFlowCart: vi.fn(),
  },
}))

import type { CartSelectionState } from "./useCartPersistence"
import {
  type CartItemsSnapshot,
  useOpenCartPersistence,
} from "./useOpenCartPersistence"

const STORAGE_KEY = "open-cart:festival-2026:main"
const DEBOUNCE_MS = 800

const product = {
  id: "product-1",
  name: "T-shirt",
  price: 20,
  is_active: true,
  category: "merch",
} as ProductsPass

const emptySelection: CartSelectionState = {
  selectedPasses: [],
  housing: null,
  accommodations: [],
  merch: [],
  patron: null,
  selectedMealPlans: [],
  dynamicItems: {},
  promoCode: "",
  promoCodeValid: false,
  insurance: false,
  currentStep: "passes",
}

const withMerch: CartSelectionState = {
  ...emptySelection,
  merch: [
    {
      productId: product.id,
      product,
      quantity: 1,
      unitPrice: 20,
      totalPrice: 20,
    },
  ],
}

const savedItems: CartItemsSnapshot = {
  lines: [
    {
      kind: "product",
      assignment: { kind: "unassigned" },
      step_type: "merch",
      product_id: product.id,
      quantity: 1,
      price: null,
    },
  ],
  recipients: [],
  promo_code: null,
  insurance: false,
  current_step: null,
}

function readStored() {
  const raw = window.localStorage.getItem(STORAGE_KEY)
  return raw
    ? (JSON.parse(raw) as {
        items: CartItemsSnapshot
        cartId: string | null
        restoreToken: string | null
      })
    : null
}

function renderPersistence(buyerEmail = "buyer@example.com") {
  const selectionStateRef = { current: emptySelection }
  const hasRestoredCheckoutRef = { current: false }
  const paymentCompleteRef = { current: false }
  const { result } = renderHook(() =>
    useOpenCartPersistence({
      popupSlug: "festival-2026",
      flowSlug: "main",
      enabled: true,
      selectionStateRef,
      products: [product],
      housingPricePerDay: true,
      restorationSetters: {
        setHousing: vi.fn(),
        setAccommodations: vi.fn(),
        setMerch: vi.fn(),
        setPatron: vi.fn(),
        setMealPlans: vi.fn(),
        setInsurance: vi.fn(),
        setDynamicItems: vi.fn(),
      },
      hasRestoredCheckoutRef,
      paymentCompleteRef,
      buyerEmail,
      initialStep: "passes",
    }),
  )
  /** Change the selection and let the debounced save run to completion. */
  const select = async (state: CartSelectionState) => {
    selectionStateRef.current = state
    result.current.scheduleSave()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DEBOUNCE_MS + 10)
    })
  }
  return { result, select }
}

function lastUpsertLines() {
  const calls = vi.mocked(CheckoutService.upsertFlowCart).mock.calls
  return calls.at(-1)?.[0].requestBody.items.lines
}

describe("useOpenCartPersistence — emptying the cart", () => {
  beforeEach(() => {
    vi.useFakeTimers()
    window.localStorage.clear()
    vi.mocked(CheckoutService.upsertFlowCart).mockReset()
    vi.mocked(CheckoutService.restoreFlowCart).mockReset()
    vi.mocked(CheckoutService.upsertFlowCart).mockImplementation(
      ({ requestBody }) =>
        Promise.resolve({
          id: "cart-1",
          popup_id: "popup-1",
          email: requestBody.email,
          items: requestBody.items,
          restore_token: null,
        }) as never,
    )
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it("persists an empty cart locally and to the backend when the last item is removed", async () => {
    const { select } = renderPersistence()

    await select(withMerch)
    expect(readStored()?.items.lines).toHaveLength(1)
    expect(lastUpsertLines()).toHaveLength(1)

    await select(emptySelection)

    expect(readStored()).toMatchObject({ cartId: "cart-1" })
    expect(readStored()?.items.lines).toEqual([])
    expect(CheckoutService.upsertFlowCart).toHaveBeenCalledTimes(2)
    expect(lastUpsertLines()).toEqual([])
  })

  it("persists the removal of a restored cart's last item", async () => {
    window.localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({ items: savedItems, cartId: null, restoreToken: null }),
    )
    const { select } = renderPersistence("")

    // The restored item shows up in the live selection, then is removed.
    await select(withMerch)
    await select(emptySelection)

    expect(readStored()?.items.lines).toEqual([])
  })

  it("does not overwrite a saved cart with the empty state before hydration lands", async () => {
    window.localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        items: savedItems,
        cartId: "cart-1",
        restoreToken: null,
      }),
    )
    const { select } = renderPersistence()

    // The provider schedules a save on mount while the selection is still empty.
    await select(emptySelection)

    expect(readStored()?.items).toEqual(savedItems)
    expect(readStored()?.cartId).toBe("cart-1")
    // Only the mount token-refresh upsert ran, and it carried the saved items.
    for (const [{ requestBody }] of vi.mocked(CheckoutService.upsertFlowCart)
      .mock.calls) {
      expect(requestBody.items).toEqual(savedItems)
    }
  })

  it("never writes anything for a visitor who never picked an item", async () => {
    const { result, select } = renderPersistence()

    await select(emptySelection)
    await act(async () => {
      await result.current.flushSave()
    })

    expect(readStored()).toBeNull()
    expect(CheckoutService.upsertFlowCart).not.toHaveBeenCalled()
  })

  it("does not create a backend cart just to hold an emptied local cart", async () => {
    vi.mocked(CheckoutService.upsertFlowCart).mockRejectedValue(
      new Error("offline"),
    )
    const { select } = renderPersistence()

    await select(withMerch)
    expect(CheckoutService.upsertFlowCart).toHaveBeenCalledTimes(1)

    await select(emptySelection)

    // Local copy is emptied, but with no backend cart there is nothing to PUT.
    expect(readStored()?.items.lines).toEqual([])
    expect(CheckoutService.upsertFlowCart).toHaveBeenCalledTimes(1)
  })

  it("flushSave persists an emptied cart to an existing backend cart", async () => {
    const { result, select } = renderPersistence()

    await select(withMerch)
    await select(emptySelection)
    vi.mocked(CheckoutService.upsertFlowCart).mockClear()

    await act(async () => {
      await result.current.flushSave()
    })

    expect(CheckoutService.upsertFlowCart).toHaveBeenCalledTimes(1)
    expect(lastUpsertLines()).toEqual([])
    expect(readStored()?.items.lines).toEqual([])
  })
})
