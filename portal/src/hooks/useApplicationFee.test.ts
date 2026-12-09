import { describe, expect, it } from "vitest"
import { mapApplicationFeeConflict } from "./useApplicationFee"

function apiError(status: number, detail: unknown) {
  return Object.assign(new Error("Conflict"), { status, body: { detail } })
}

describe("mapApplicationFeeConflict", () => {
  it("resumes an existing pending checkout", () => {
    expect(
      mapApplicationFeeConflict(
        apiError(
          409,
          "A pending fee payment already exists. Checkout URL: https://pay.example/c/1",
        ),
      ),
    ).toEqual({
      outcome: "already_pending",
      checkoutUrl: "https://pay.example/c/1",
    })
  })

  it("recognises a fee that was already paid", () => {
    expect(
      mapApplicationFeeConflict(
        apiError(409, "The application fee has already been paid"),
      ),
    ).toEqual({ outcome: "already_paid", checkoutUrl: "" })
  })

  it("matches the already-paid detail case-insensitively", () => {
    expect(
      mapApplicationFeeConflict(
        apiError(409, "the application fee has ALREADY BEEN PAID."),
      )?.outcome,
    ).toBe("already_paid")
  })

  it("keeps an unrecognised 409 as already pending without URL", () => {
    expect(mapApplicationFeeConflict(apiError(409, "Conflict"))).toEqual({
      outcome: "already_pending",
      checkoutUrl: "",
    })
  })

  it("ignores non-409 errors", () => {
    expect(
      mapApplicationFeeConflict(
        apiError(400, "The application fee has already been paid"),
      ),
    ).toBeNull()
    expect(mapApplicationFeeConflict(new Error("network"))).toBeNull()
    expect(mapApplicationFeeConflict(undefined)).toBeNull()
  })
})
