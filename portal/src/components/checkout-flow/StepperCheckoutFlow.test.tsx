import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import StepperCheckoutFlow from "./StepperCheckoutFlow"

const submitPayment = vi.fn().mockResolvedValue({ success: true })

let cityOverride: Record<string, unknown> | null = null
let availableStepsOverride: string[] | null = null
let stepConfigsOverride: Record<string, unknown>[] | null = null
let hasAnyCartItemsOverride: boolean | null = null
let buyerCompleteOverride: boolean | null = null
let flowConfigError: string | null = null
let isInitialLoading = false
const retryFlowConfig = vi.fn()

const markBuyerFieldsTouched = vi.fn()
const triggerCheckoutToast = vi.fn()
const dismissCheckoutToast = vi.fn()

vi.mock("next/navigation", () => ({
  useParams: () => ({ popupSlug: "popup-a" }),
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ replace: vi.fn() }),
}))

// next/font/google relies on the Next.js SWC compiler plugin and throws
// when imported through plain Vite/Vitest — stub it with the shape
// StepperCheckoutFlow/fonts.ts actually reads (`.variable`).
vi.mock("next/font/google", () => ({
  Amarante: () => ({ variable: "--font-amanita-display" }),
  Oswald: () => ({ variable: "--font-amanita-condensed" }),
  Quicksand: () => ({ variable: "--font-amanita-sans" }),
}))

let amanitaConfirmProps: Record<string, unknown> | null = null

vi.mock("@/providers/checkoutProvider", () => ({
  useCheckout: () => ({
    availableSteps: availableStepsOverride ?? ["passes", "confirm"],
    stepConfigs: stepConfigsOverride ?? [],
    submitPayment,
    isInitialLoading,
    flowConfigError,
    retryFlowConfig,
    markStepVisited: vi.fn(),
    // Open checkout (`/checkout/[popupSlug]`) routes ticket picks to
    // cart.dynamicItems, never cart.passes — see useTicketsStep.ts:284,336.
    // The mock mirrors that, so gating the pay button on `passes` fails here
    // the way it fails in a real open checkout.
    cart: { passes: [], housing: null, merch: [], patron: null },
    hasAnyCartItems: hasAnyCartItemsOverride ?? true,
    summary: { grandTotal: 100, itemCount: 1 },
    isSubmitting: false,
    termsAccepted: true,
    // Buyer gating. The provider already owns this contract — CartFooter
    // (the scrolly funnel's bar) drives the same four.
    isBuyerInfoComplete: buyerCompleteOverride ?? true,
    getBuyerInvalidFields: () =>
      (buyerCompleteOverride ?? true) ? [] : ["email", "phone"],
    findFirstIncompleteStep: () =>
      (buyerCompleteOverride ?? true) ? null : "buyer",
    markBuyerFieldsTouched,
    triggerCheckoutToast,
    dismissCheckoutToast,
  }),
}))

vi.mock("@/providers/cityProvider", () => ({
  useCityProvider: () => ({
    getCity: () => cityOverride ?? { terms_and_conditions_url: null },
  }),
}))

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (k: string) => k }),
}))

vi.mock("./SectionHeader", () => ({ default: () => <div>section-header</div> }))
vi.mock("./CheckoutToast", () => ({ default: () => <div>toast</div> }))
vi.mock("./DynamicProductStep", () => ({
  default: () => <div>dynamic-step</div>,
}))
vi.mock("./steps/PassSelectionSection", () => ({
  default: () => <div>pass-step</div>,
}))
vi.mock("./steps/OpenCheckoutBuyerStep", () => ({
  default: () => <div>buyer-step</div>,
}))
vi.mock("./skins/amanita/AmanitaBuyerStep", () => ({
  default: () => <div>amanita-buyer-step</div>,
}))
vi.mock("./skins/amanita/AmanitaCatalogSection", () => ({
  default: () => <div>amanita-catalog</div>,
}))
// Captured rather than rendered for real: what matters at this seam is which
// props the bar hands down, and the real section needs a provider surface this
// suite deliberately doesn't mock.
vi.mock("./skins/amanita/AmanitaConfirmSection", () => ({
  default: (props: Record<string, unknown>) => {
    amanitaConfirmProps = props
    return <div>amanita-confirm</div>
  },
}))
let confirmStepProps: { onGoToTickets?: () => void } | null = null
vi.mock("./steps/ConfirmStep", () => ({
  default: (props: { onGoToTickets?: () => void }) => {
    confirmStepProps = props
    return <div>confirm-step</div>
  },
}))
vi.mock("./registries/stepRegistry", () => ({
  shouldUseDynamicStep: () => false,
}))
vi.mock("@/components/ui/Loader", () => ({ Loader: () => <div>loading</div> }))
vi.mock("@/types/checkout", () => ({ formatCurrency: (n: number) => `$${n}` }))

describe("StepperCheckoutFlow", () => {
  beforeEach(() => {
    submitPayment.mockClear()
    cityOverride = null
    availableStepsOverride = null
    stepConfigsOverride = null
    hasAnyCartItemsOverride = null
    buyerCompleteOverride = null
    flowConfigError = null
    isInitialLoading = false
    retryFlowConfig.mockReset()
    amanitaConfirmProps = null
    confirmStepProps = null
    markBuyerFieldsTouched.mockClear()
    triggerCheckoutToast.mockClear()
    dismissCheckoutToast.mockClear()
  })

  it("hides the checkout while settings are pending", () => {
    isInitialLoading = true
    render(<StepperCheckoutFlow />)
    expect(screen.getByText("loading")).toBeTruthy()
    expect(screen.queryByTestId("stepper-next")).toBeNull()
  })

  it("shows a retry instead of the payment bar when settings fail", () => {
    flowConfigError = "Checkout fees could not be loaded"
    render(<StepperCheckoutFlow />)
    expect(screen.getByRole("alert").textContent).toBe(flowConfigError)
    expect(screen.queryByTestId("stepper-next")).toBeNull()
    fireEvent.click(
      screen.getByRole("button", { name: "checkout.config_retry" }),
    )
    expect(retryFlowConfig).toHaveBeenCalledOnce()
    expect(submitPayment).not.toHaveBeenCalled()
  })

  // The buyer form is the only step with formal field validation, and the
  // stepper lets you leave it behind or skip it via the nav pills. Without a
  // gate at these two exits, the first sign of a missed field is a rejected
  // purchase.
  describe("buyer-form gating", () => {
    const WITH_BUYER = ["passes", "buyer", "confirm"]

    it("blocks Continue on the buyer step while the form is incomplete", () => {
      availableStepsOverride = WITH_BUYER
      buyerCompleteOverride = false
      render(<StepperCheckoutFlow />)
      fireEvent.click(screen.getByTestId("stepper-next")) // passes → buyer
      expect(screen.getByText("buyer-step")).toBeTruthy()

      fireEvent.click(screen.getByTestId("stepper-next")) // attempt → confirm

      expect(screen.getByText("buyer-step")).toBeTruthy()
      expect(screen.queryByText("confirm-step")).toBeNull()
      expect(markBuyerFieldsTouched).toHaveBeenCalledWith(["email", "phone"])
    })

    it("lets Continue through once the buyer form is complete", () => {
      availableStepsOverride = WITH_BUYER
      buyerCompleteOverride = true
      render(<StepperCheckoutFlow />)
      fireEvent.click(screen.getByTestId("stepper-next")) // passes → buyer
      fireEvent.click(screen.getByTestId("stepper-next")) // buyer → confirm

      expect(screen.getByText("confirm-step")).toBeTruthy()
      expect(markBuyerFieldsTouched).not.toHaveBeenCalled()
    })

    it("bounces pay back to the buyer step instead of submitting", async () => {
      availableStepsOverride = WITH_BUYER
      buyerCompleteOverride = false
      render(<StepperCheckoutFlow />)
      // Reach confirm via the nav pills, the way a shopper skips the form.
      fireEvent.click(screen.getByText("Review & Confirm"))
      expect(screen.getByText("confirm-step")).toBeTruthy()

      fireEvent.click(screen.getByTestId("stepper-next")) // → pay

      await waitFor(() => expect(screen.getByText("buyer-step")).toBeTruthy())
      expect(submitPayment).not.toHaveBeenCalled()
      expect(markBuyerFieldsTouched).toHaveBeenCalledWith(["email", "phone"])
    })
  })

  it("enables pay when the cart holds only dynamic items", () => {
    render(<StepperCheckoutFlow />)
    fireEvent.click(screen.getByTestId("stepper-next")) // → confirm (last)

    const pay = screen.getByTestId("stepper-next") as HTMLButtonElement
    expect(pay.disabled).toBe(false)
  })

  it("disables pay when the cart is empty", () => {
    hasAnyCartItemsOverride = false
    render(<StepperCheckoutFlow />)
    fireEvent.click(screen.getByTestId("stepper-next")) // → confirm (last)

    const pay = screen.getByTestId("stepper-next") as HTMLButtonElement
    expect(pay.disabled).toBe(true)
  })

  // With nothing in the cart the total is $0, which used to resolve to
  // "Claim Pass": a disabled button offering a free pass. It names what is
  // missing instead.
  it("asks for a ticket instead of offering Claim Pass on an empty cart", () => {
    hasAnyCartItemsOverride = false
    render(<StepperCheckoutFlow />)
    fireEvent.click(screen.getByTestId("stepper-next")) // → confirm (last)

    const pay = screen.getByTestId("stepper-next")
    expect(pay.textContent).toBe("checkout.actions.select_ticket")
    expect(pay.textContent).not.toContain("checkout.actions.claim_pass")
  })

  it("renders only the first section initially", () => {
    render(<StepperCheckoutFlow />)
    expect(screen.getByText("pass-step")).toBeTruthy()
    expect(screen.queryByText("confirm-step")).toBeNull()
  })

  it("keeps Back and Total on a non-content-only first step", () => {
    render(<StepperCheckoutFlow />)

    expect(screen.getByText("common.back")).toBeTruthy()
    expect(screen.getByText("$100")).toBeTruthy()
  })

  it("advances to the next section via the contextual CTA", () => {
    render(<StepperCheckoutFlow />)
    fireEvent.click(screen.getByTestId("stepper-next"))
    expect(screen.getByText("confirm-step")).toBeTruthy()
  })

  it("calls submitPayment on the last section", async () => {
    render(<StepperCheckoutFlow />)
    fireEvent.click(screen.getByTestId("stepper-next")) // → confirm (last)
    fireEvent.click(screen.getByTestId("stepper-next")) // → pay
    await waitFor(() => expect(submitPayment).toHaveBeenCalledTimes(1))
  })

  it("continues through informational sections and pays on Review, the last step", async () => {
    availableStepsOverride = ["passes", "gallery", "faqs", "confirm"]
    stepConfigsOverride = [
      { id: "t", step_type: "tickets", title: "Tickets" },
      {
        id: "g",
        step_type: "gallery",
        title: "Gallery",
        template: "image-gallery",
      },
      { id: "f", step_type: "faqs", title: "FAQs", template: "faqs" },
      { id: "c", step_type: "confirm", title: "Review & Confirm" },
    ]
    render(<StepperCheckoutFlow />)
    const next = () => screen.getByTestId("stepper-next")
    expect(next().textContent).toBe("Gallery")
    fireEvent.click(next()) // → Gallery
    expect(next().textContent).toBe("FAQs")
    fireEvent.click(next()) // → FAQs
    expect(next().textContent).toBe("Review & Confirm")
    fireEvent.click(next()) // → Review (last)
    expect(screen.getByText("confirm-step")).toBeTruthy()
    expect(next().textContent).toBe("checkout.actions.pay")
    expect(submitPayment).not.toHaveBeenCalled()
    fireEvent.click(next()) // → pay
    await waitFor(() => expect(submitPayment).toHaveBeenCalledTimes(1))
  })

  it("hands the Confirm step a way back to the first product step", () => {
    render(<StepperCheckoutFlow />)
    fireEvent.click(screen.getByTestId("stepper-next")) // → confirm
    expect(screen.getByText("confirm-step")).toBeTruthy()

    act(() => confirmStepProps?.onGoToTickets?.())
    expect(screen.getByText("pass-step")).toBeTruthy()
    expect(screen.queryByText("confirm-step")).toBeNull()
  })

  describe("nav start content (standalone back to portal)", () => {
    it("pins it to the bar's left edge with a gutter of its own", () => {
      const { container } = render(
        <StepperCheckoutFlow
          navStartContent={<a href="/portal/popup-a">back-to-portal</a>}
        />,
      )

      const slot = screen.getByText("back-to-portal").parentElement
      expect(slot?.classList).toContain("left-2")
      expect(slot?.classList).toContain("pointer-events-auto")
      const header = container.querySelector("header")
      expect(header?.classList).toContain("pl-12")
      expect(header?.classList).toContain("sm:pl-40")
    })

    it("adds no left gutter when there is nothing to show", () => {
      const { container } = render(<StepperCheckoutFlow />)

      expect(container.querySelector("header")?.className).not.toContain(
        "pl-12",
      )
    })
  })

  // Direction arrows on the bar's two buttons. They're decoration, so they are
  // asserted on the DOM rather than through the accessible name — which they
  // must leave alone, since the rest of this suite finds these buttons by it.
  describe("bottom-bar arrows", () => {
    it("points Back left and the forward CTA right", () => {
      const { container } = render(<StepperCheckoutFlow />)
      fireEvent.click(screen.getByTestId("stepper-next")) // → confirm (last)

      const back = screen.getByRole("button", { name: "common.back" })
      expect(back.querySelector(".lucide-arrow-left")).toBeTruthy()
      expect(
        screen.getByTestId("stepper-next").querySelector(".lucide-arrow-right"),
      ).toBeTruthy()
      expect(container.querySelector(".lucide-arrow-left")).toBeTruthy()
    })

    it("keeps the arrows out of the buttons' accessible names", () => {
      render(<StepperCheckoutFlow />)
      // An <svg> contributes no text, so the label is all that's left — this
      // is what keeps `getByRole({ name })` working across the suite.
      expect(screen.getByTestId("stepper-next").textContent?.trim()).toBe(
        "Review & Confirm",
      )
    })
  })

  describe("skin", () => {
    const AMANITA_CITY = {
      terms_and_conditions_url: null,
      theme_config: { checkout_skin: "amanita" },
    }
    const FAQS_STEP_CONFIG = {
      id: "faqs-config-1",
      step_type: "faqs",
      title: "FAQs",
      template: "faqs",
      show_in_navbar: true,
      template_config: {
        items: [
          { question: "When does it start?", answer: "Noon sharp." },
          { question: "Can I camp?", answer: "Yes, camping included." },
        ],
      },
    }
    const PASSES_STEP_CONFIG = {
      id: "passes-config-1",
      step_type: "passes",
      title: "Select Your Passes",
      template: "catalog",
      template_config: null,
    }

    it("applies the checkout-amanita wrapper class when the popup's skin is amanita", () => {
      cityOverride = {
        terms_and_conditions_url: null,
        theme_config: { checkout_skin: "amanita" },
      }
      const { container } = render(<StepperCheckoutFlow />)
      expect(container.querySelector(".checkout-amanita")).toBeTruthy()
    })

    it("does not apply the checkout-amanita wrapper class for the default skin", () => {
      const { container } = render(<StepperCheckoutFlow />)
      expect(container.querySelector(".checkout-amanita")).toBeNull()
    })

    it("marks amanita as owning its typography so the theme font skips it", () => {
      // globals.css exempts `[data-skin-typography] *` from the theme heading
      // font. Without this attribute an admin's Google Font pick would leak
      // into amanita's headings and override the skin's own faces.
      cityOverride = {
        terms_and_conditions_url: null,
        theme_config: { checkout_skin: "amanita" },
      }
      const { container } = render(<StepperCheckoutFlow />)
      expect(container.querySelector("[data-skin-typography]")).toBeTruthy()
    })

    it("leaves the default skin open to the theme font", () => {
      const { container } = render(<StepperCheckoutFlow />)
      expect(container.querySelector("[data-skin-typography]")).toBeNull()
    })

    /* The amanita chrome is `fixed`, and a fixed element scroll-chains to the
       viewport rather than to the page's `overflow-y-auto` scroller — so any
       hit-testable full-bleed layer swallows the wheel across the strip it
       covers. The gradient bar has to stay transparent to the pointer, with
       `-auto` restored on the pills. Same contract as the bottom bar's. */
    it("lets the wheel through the amanita nav gradient while its controls stay clickable", () => {
      cityOverride = AMANITA_CITY
      stepConfigsOverride = [PASSES_STEP_CONFIG]
      const { container } = render(
        <StepperCheckoutFlow
          navExtraContent={<button type="button">language</button>}
        />,
      )

      const nav = container.querySelector('nav[aria-label="Checkout sections"]')
      const bar = nav?.parentElement as HTMLElement
      expect(bar.classList.contains("pointer-events-none")).toBe(true)
      expect(nav?.classList.contains("pointer-events-auto")).toBe(true)
      // The language switcher lives in the bar but outside the <nav>, so it
      // needs its own opt-in — it was briefly unclickable without one.
      const extra = screen.getByText("language").parentElement as HTMLElement
      expect(extra.classList.contains("pointer-events-auto")).toBe(true)
    })

    it("keeps the default skin's nav bar full-width and owned by checkout tokens", () => {
      stepConfigsOverride = [PASSES_STEP_CONFIG]
      const { container } = render(<StepperCheckoutFlow />)

      const nav = container.querySelector('nav[aria-label="Checkout sections"]')
      const bar = nav?.parentElement as HTMLElement
      const activePill = nav?.querySelector(
        '[aria-current="step"]',
      ) as HTMLElement
      const inactivePill = Array.from(
        nav?.querySelectorAll("button") ?? [],
      ).find((button) => button !== activePill) as HTMLElement
      expect(bar.classList).toContain("bg-checkout-navbar-bg")
      expect(bar.className).not.toContain("bg-background")
      expect(activePill.classList).toContain("bg-checkout-badge-bg")
      expect(activePill.classList).toContain("text-checkout-nav-text")
      expect(inactivePill.className).toContain("text-checkout-nav-text/70")
    })

    it("keeps the default footer and primary action owned by checkout tokens", () => {
      render(<StepperCheckoutFlow />)
      const cta = screen.getByTestId("stepper-next")
      const back = screen.getByRole("button", { name: "common.back" })
      const total = screen.getByText("$100")
      const footer = cta.parentElement as HTMLElement

      expect(footer.classList).toContain("bg-checkout-bottom-bar-bg")
      expect(footer.classList).toContain("text-checkout-bottom-bar-text")
      expect(footer.className).not.toContain("bg-background")
      expect(back.className).toContain("text-checkout-bottom-bar-text/60")
      expect(total.classList).toContain("text-checkout-bottom-bar-text")
      expect(cta.classList).toContain("bg-checkout-button")
      expect(cta.classList).toContain("text-checkout-button-title")
    })

    /* The card's CTA pays for the same order as the bar's, so the two must
       read the same. They drifted once already — "Confirmar compra" in the
       card against "Pagar" in the bar — because the card derived its own. */
    it("hands the confirm card the bar's own pay label", () => {
      cityOverride = AMANITA_CITY
      render(<StepperCheckoutFlow />)
      fireEvent.click(screen.getByTestId("stepper-next")) // → confirm (last)

      const bar = screen.getByTestId("stepper-next")
      expect(amanitaConfirmProps?.payLabel).toBe("checkout.actions.pay")
      expect(bar.textContent).toContain(amanitaConfirmProps?.payLabel)
    })

    it("omits the generic header for amanita steps that render their own", () => {
      cityOverride = AMANITA_CITY
      stepConfigsOverride = [PASSES_STEP_CONFIG]
      render(<StepperCheckoutFlow />)

      // AmanitaCatalogSection wraps itself in SectionShell, which already
      // renders the step's title + description in the skin's design.
      expect(screen.getByText("amanita-catalog")).toBeTruthy()
      expect(screen.queryByText("section-header")).toBeNull()
    })

    it("keeps the generic header for amanita content-only steps", () => {
      // Setup copied from the existing "keeps hero-template steps on
      // DynamicProductStep" test: the step_type stays a real one and the
      // `hero` goes in `template`, which is what the routing reads.
      cityOverride = AMANITA_CITY
      availableStepsOverride = ["housing", "confirm"]
      stepConfigsOverride = [
        {
          id: "hero-config-1",
          step_type: "housing",
          title: "Hero",
          template: "hero",
          template_config: null,
        },
      ]
      render(<StepperCheckoutFlow />)

      // hero/rich-text/gallery/video render bare variants with no
      // SectionShell — they'd have no title at all without this.
      expect(screen.getByText("dynamic-step")).toBeTruthy()
      expect(screen.getByText("section-header")).toBeTruthy()
    })

    it("keeps the generic header for the default skin", () => {
      stepConfigsOverride = [PASSES_STEP_CONFIG]
      render(<StepperCheckoutFlow />)
      expect(screen.getByText("section-header")).toBeTruthy()
    })

    it("routes the buyer step to AmanitaBuyerStep when the skin is amanita", () => {
      cityOverride = {
        terms_and_conditions_url: null,
        theme_config: { checkout_skin: "amanita" },
      }
      availableStepsOverride = ["buyer", "confirm"]
      render(<StepperCheckoutFlow />)
      expect(screen.getByText("amanita-buyer-step")).toBeTruthy()
      expect(screen.queryByText("buyer-step")).toBeNull()
    })

    it("routes the buyer step to OpenCheckoutBuyerStep for the default skin", () => {
      availableStepsOverride = ["buyer", "confirm"]
      render(<StepperCheckoutFlow />)
      expect(screen.getByText("buyer-step")).toBeTruthy()
      expect(screen.queryByText("amanita-buyer-step")).toBeNull()
    })

    describe("product steps", () => {
      it("routes a passes/tickets product step to AmanitaCatalogSection for amanita", () => {
        cityOverride = AMANITA_CITY
        stepConfigsOverride = [
          {
            id: "passes-config-1",
            step_type: "passes",
            title: "Select Your Passes",
            template: "catalog",
            template_config: null,
          },
        ]
        render(<StepperCheckoutFlow />)
        expect(screen.getByText("amanita-catalog")).toBeTruthy()
        expect(screen.queryByText("pass-step")).toBeNull()
        expect(screen.queryByText("dynamic-step")).toBeNull()
      })

      it("falls through to PassSelectionSection (not AmanitaCatalogSection) for a config-less amanita passes step", () => {
        // Regression test (final-review fix): a `passes` step with no
        // matching stepConfig must NOT be routed to AmanitaCatalogSection —
        // that component dereferences `stepConfig.step_type`/
        // `.template_config` and crashes on a null/undefined stepConfig.
        cityOverride = AMANITA_CITY
        availableStepsOverride = ["passes"]
        stepConfigsOverride = []
        expect(() => render(<StepperCheckoutFlow />)).not.toThrow()
        expect(screen.queryByText("amanita-catalog")).toBeNull()
        expect(screen.getByText("pass-step")).toBeTruthy()
      })

      it("routes a non-passes config-carrying product step to AmanitaCatalogSection for amanita", () => {
        cityOverride = AMANITA_CITY
        availableStepsOverride = ["housing", "confirm"]
        stepConfigsOverride = [
          {
            id: "housing-config-1",
            step_type: "housing",
            title: "Housing",
            template: "housing-date",
            template_config: null,
          },
        ]
        render(<StepperCheckoutFlow />)
        expect(screen.getByText("amanita-catalog")).toBeTruthy()
        expect(screen.queryByText("dynamic-step")).toBeNull()
      })

      it("keeps hero-template steps on DynamicProductStep for amanita (not the catalog)", () => {
        cityOverride = AMANITA_CITY
        availableStepsOverride = ["housing", "confirm"]
        stepConfigsOverride = [
          {
            id: "hero-config-1",
            step_type: "housing",
            title: "Hero",
            template: "hero",
            template_config: null,
          },
        ]
        render(<StepperCheckoutFlow />)
        expect(screen.getByText("dynamic-step")).toBeTruthy()
        expect(screen.queryByText("amanita-catalog")).toBeNull()
      })

      it("keeps the default skin's product-step rendering unchanged (no AmanitaCatalogSection)", () => {
        render(<StepperCheckoutFlow />)
        expect(screen.getByText("pass-step")).toBeTruthy()
        expect(screen.queryByText("amanita-catalog")).toBeNull()
      })
    })

    describe("FAQs global drawer (amanita only)", () => {
      beforeEach(() => {
        cityOverride = AMANITA_CITY
        availableStepsOverride = ["faqs", "passes"]
        stepConfigsOverride = [FAQS_STEP_CONFIG, PASSES_STEP_CONFIG]
      })

      it("excludes the faqs step from the linear pills/sections and shows a separate FAQs pill", () => {
        render(<StepperCheckoutFlow />)
        // the faqs step is not a linear step: no pill carries its title verbatim
        expect(screen.queryByText("FAQs", { selector: "button" })).toBeNull()
        // the pass step (next in line) renders immediately, active index 0 —
        // routed to the Amanita catalog (Task 12) since this describe block
        // runs under the amanita skin
        expect(screen.getByText("amanita-catalog")).toBeTruthy()
        // the dedicated FAQs pill exists instead
        expect(
          screen.getByRole("button", {
            name: "checkout.amanita.faqs_pill_label",
          }),
        ).toBeTruthy()
        // dialog is closed until the pill is clicked
        expect(screen.queryByRole("dialog")).toBeNull()
      })

      it("opens the dialog when the FAQs pill is clicked, and Escape closes it", () => {
        render(<StepperCheckoutFlow />)
        fireEvent.click(
          screen.getByRole("button", {
            name: "checkout.amanita.faqs_pill_label",
          }),
        )
        const dialog = screen.getByRole("dialog")
        expect(dialog).toBeTruthy()
        expect(screen.getByText("When does it start?")).toBeTruthy()

        fireEvent.keyDown(document, { key: "Escape" })
        expect(screen.queryByRole("dialog")).toBeNull()
      })
    })

    it("renders the faqs step inline (no drawer) for the default skin", () => {
      availableStepsOverride = ["faqs", "passes"]
      stepConfigsOverride = [FAQS_STEP_CONFIG]
      render(<StepperCheckoutFlow />)
      // faqs stays a normal step: rendered inline via DynamicProductStep
      expect(screen.getByText("dynamic-step")).toBeTruthy()
      expect(
        screen.queryByRole("button", {
          name: "checkout.amanita.faqs_pill_label",
        }),
      ).toBeNull()
    })

    it("renders the logo-hongo image (not text) as the first pill for amanita", () => {
      cityOverride = AMANITA_CITY
      const { container } = render(<StepperCheckoutFlow />)
      const nav = screen.getByRole("navigation", {
        name: "Checkout sections",
      })
      const firstPillImg = nav.querySelector("button img")
      expect(firstPillImg).toBeTruthy()
      expect(screen.getByText("checkout.amanita.nav_home_sr")).toBeTruthy()
      expect(container).toBeTruthy()
    })

    it("does not render a logo image as the first pill for the default skin", () => {
      render(<StepperCheckoutFlow />)
      const nav = screen.getByRole("navigation", {
        name: "Checkout sections",
      })
      expect(nav.querySelector("button img")).toBeNull()
    })

    it("shows a cart-count badge on the Confirm pill for amanita when items are in the cart", () => {
      cityOverride = AMANITA_CITY
      render(<StepperCheckoutFlow />)
      const nav = screen.getByRole("navigation", {
        name: "Checkout sections",
      })
      const confirmPill = Array.from(nav.querySelectorAll("button")).find(
        (btn) => btn.textContent?.includes("Review & Confirm"),
      )
      expect(confirmPill).toBeTruthy()
      expect(confirmPill?.textContent).toContain("1")
    })

    const HERO_STEP_CONFIG = {
      id: "hero-config-1",
      step_type: "hero",
      title: "Hero",
      template: "hero",
      show_in_navbar: true,
      template_config: {
        cta_label: "Ver Entradas →",
        cta_hint: "Elegí tu entrada para comenzar",
      },
    }

    it("renders the intro bottom bar on a content-only first step", () => {
      cityOverride = AMANITA_CITY
      availableStepsOverride = ["hero", "passes"]
      stepConfigsOverride = [HERO_STEP_CONFIG]

      render(<StepperCheckoutFlow />)

      expect(screen.getByText("Elegí tu entrada para comenzar")).toBeTruthy()
      expect(screen.getByTestId("stepper-next").textContent).toBe(
        "Ver Entradas →",
      )
      expect(screen.queryByText("common.back")).toBeNull()
      expect(screen.queryByText("$100")).toBeNull()
    })

    it("intro CTA advances, and the standard bar returns", () => {
      cityOverride = AMANITA_CITY
      availableStepsOverride = ["hero", "passes"]
      stepConfigsOverride = [HERO_STEP_CONFIG]

      render(<StepperCheckoutFlow />)
      fireEvent.click(screen.getByTestId("stepper-next"))

      expect(screen.getByText("pass-step")).toBeTruthy()
      expect(screen.getByText("common.back")).toBeTruthy()
      expect(screen.getByText("$100")).toBeTruthy()
    })

    it("falls back to the next section label when no cta_label is set", () => {
      cityOverride = AMANITA_CITY
      availableStepsOverride = ["hero", "passes"]
      stepConfigsOverride = [{ ...HERO_STEP_CONFIG, template_config: {} }]

      render(<StepperCheckoutFlow />)

      // "passes" has no matching stepConfig here (only the "hero" step does),
      // so deriveCheckoutSections falls back to DEFAULT_LABELS.passes.
      expect(screen.getByTestId("stepper-next").textContent).toBe(
        "Select Your Passes",
      )
      expect(screen.queryByText("common.back")).toBeNull()
    })

    it("falls back to the next section label when cta_label is cleared to an empty string", () => {
      // Regression test (final-review fix): the backoffice's HeroConfig.tsx
      // writes text fields verbatim, so an admin clearing the "Bottom bar
      // CTA" input persists cta_label: "" — not undefined. `??` doesn't
      // coalesce "", so the CTA rendered blank. Must fall back just like
      // the absent-cta_label case above.
      cityOverride = AMANITA_CITY
      availableStepsOverride = ["hero", "passes"]
      stepConfigsOverride = [
        { ...HERO_STEP_CONFIG, template_config: { cta_label: "" } },
      ]

      render(<StepperCheckoutFlow />)

      expect(screen.getByTestId("stepper-next").textContent).toBe(
        "Select Your Passes",
      )
      expect(screen.queryByText("common.back")).toBeNull()
    })

    it("routes rich-text steps to DynamicProductStep, not the catalog", () => {
      cityOverride = AMANITA_CITY
      availableStepsOverride = ["housing", "confirm"]
      stepConfigsOverride = [
        {
          id: "rich-text-config-1",
          step_type: "housing",
          title: "Info",
          template: "rich-text",
          template_config: null,
        },
      ]

      render(<StepperCheckoutFlow />)

      expect(screen.getByText("dynamic-step")).toBeTruthy()
      expect(screen.queryByText("amanita-catalog")).toBeNull()
    })
  })

  // The organizer names this button on the confirm step. The string arrives
  // already translated — the backend overlays the shopper's language onto
  // `template_config` before it reaches the client — so there is nothing to
  // translate here; an authored label simply wins over the built-in wording.
  describe("organizer-authored pay label", () => {
    const AMANITA_CITY = {
      terms_and_conditions_url: null,
      theme_config: { checkout_skin: "amanita" },
    }
    const confirmStep = (templateConfig: unknown) => ({
      id: "confirm-config-1",
      step_type: "confirm",
      title: "Review & Confirm",
      template: null,
      template_config: templateConfig,
    })

    it("puts the confirm step's cta_label on both pay buttons", () => {
      cityOverride = AMANITA_CITY
      stepConfigsOverride = [confirmStep({ cta_label: "Comprar ya" })]
      render(<StepperCheckoutFlow />)
      fireEvent.click(screen.getByTestId("stepper-next")) // → confirm (last)

      expect(screen.getByTestId("stepper-next").textContent).toBe("Comprar ya")
      expect(amanitaConfirmProps?.payLabel).toBe("Comprar ya")
    })

    it("does not put the authored label on an empty cart", () => {
      hasAnyCartItemsOverride = false
      cityOverride = AMANITA_CITY
      stepConfigsOverride = [confirmStep({ cta_label: "Comprar ya" })]
      render(<StepperCheckoutFlow />)
      fireEvent.click(screen.getByTestId("stepper-next")) // → confirm (last)

      const pay = screen.getByTestId("stepper-next") as HTMLButtonElement
      expect(pay.textContent).toBe("checkout.actions.select_ticket")
      expect(pay.disabled).toBe(true)
    })

    it("falls back to the built-in wording when the organizer wrote none", () => {
      stepConfigsOverride = [confirmStep({ cta_label: "   " })]
      render(<StepperCheckoutFlow />)
      fireEvent.click(screen.getByTestId("stepper-next")) // → confirm (last)

      expect(screen.getByTestId("stepper-next").textContent).toBe(
        "checkout.actions.pay",
      )
    })

    /* Read from the confirm step, not whichever is active — otherwise the
       label would change as the shopper moves through the funnel. The hero
       already puts its own `cta_label` on the bar for its own step. */
    it("ignores another step's cta_label", () => {
      stepConfigsOverride = [
        {
          id: "passes-config-2",
          step_type: "passes",
          title: "Select Your Passes",
          template: "catalog",
          template_config: { cta_label: "Ver Entradas" },
        },
        confirmStep(null),
      ]
      render(<StepperCheckoutFlow />)
      fireEvent.click(screen.getByTestId("stepper-next")) // → confirm (last)

      expect(screen.getByTestId("stepper-next").textContent).toBe(
        "checkout.actions.pay",
      )
    })
  })
})
