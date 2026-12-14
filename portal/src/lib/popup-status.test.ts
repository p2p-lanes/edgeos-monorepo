import { describe, expect, it } from "vitest"
import { isPopupEnded, popupEffectiveStatus } from "./popup-status"

describe("popupEffectiveStatus", () => {
  it("prefers the derived status the API sends", () => {
    expect(
      popupEffectiveStatus({ status: "active", effective_status: "ended" }),
    ).toBe("ended")
    expect(
      popupEffectiveStatus({ status: "active", effective_status: "active" }),
    ).toBe("active")
  })

  it("falls back to the stored status when the payload has none", () => {
    expect(popupEffectiveStatus({ status: "ended" })).toBe("ended")
    expect(
      popupEffectiveStatus({ status: "draft", effective_status: null }),
    ).toBe("draft")
  })
})

describe("isPopupEnded", () => {
  it("treats an active gathering past its last day as ended", () => {
    expect(isPopupEnded({ status: "active", effective_status: "ended" })).toBe(
      true,
    )
  })

  it("keeps a gathering on its last day open", () => {
    expect(isPopupEnded({ status: "active", effective_status: "active" })).toBe(
      false,
    )
  })

  it("honors a gathering an organizer ended early", () => {
    expect(isPopupEnded({ status: "ended", effective_status: "ended" })).toBe(
      true,
    )
    expect(isPopupEnded({ status: "ended" })).toBe(true)
  })

  it("is false without a popup", () => {
    expect(isPopupEnded(null)).toBe(false)
    expect(isPopupEnded(undefined)).toBe(false)
  })
})
