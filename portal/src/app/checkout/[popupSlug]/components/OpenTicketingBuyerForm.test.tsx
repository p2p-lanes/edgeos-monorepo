import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import type { ApplicationFormSchema } from "@/types/form-schema"
import { OpenTicketingBuyerForm } from "./OpenTicketingBuyerForm"

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

vi.mock("@/providers/checkoutProvider", () => ({
  useCheckout: () => ({
    getBuyerInvalidFields: () => [],
    forcedBuyerFieldsTouched: new Set<string>(),
  }),
}))

const emptySchema = {
  base_fields: {},
  custom_fields: {},
  sections: [],
} as unknown as ApplicationFormSchema

describe("OpenTicketingBuyerForm", () => {
  it("closes the card after the hero band when there are no fields to ask for", () => {
    const { container } = render(
      <OpenTicketingBuyerForm
        schema={emptySchema}
        values={{}}
        errors={{}}
        onChange={vi.fn()}
      />,
    )

    expect(screen.getByText("checkout.buyer_hero_title")).toBeTruthy()
    const card = container.querySelector('[data-edgeos-part="checkout-card"]')
    // Only the hero band: no empty padded body trailing it.
    expect(card?.children).toHaveLength(1)
    expect(card?.querySelector("section")).toBeNull()
  })
})
