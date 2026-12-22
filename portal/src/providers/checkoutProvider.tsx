"use client"

import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useRouter } from "next/navigation"
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import { useTranslation } from "react-i18next"
import { toast } from "sonner"
import {
  CHECKOUT_MODE,
  type CheckoutMode,
  resolveFlowCheckoutPolicy,
} from "@/checkout/popupCheckoutPolicy"
import {
  ApiError,
  CheckoutService,
  PaymentsService,
  type SalesFlowCheckoutConfig,
  SalesFlowsService,
  type TicketingStepPublic,
  TicketingStepsService,
} from "@/client"
import { normalizeConfirmStepOrder } from "@/components/checkout-flow/registries/stepOrder"
import { CONTENT_ONLY_TEMPLATES } from "@/components/checkout-flow/registries/templateClassification"
import { supportsQuantitySelector } from "@/components/ui/QuantitySelector"
import type { StepProductResolution } from "@/hooks/checkout"
import {
  type CartSelectionState,
  useAccommodationSelection,
  useCartPersistence,
  useCartSummary,
  useCheckoutSteps,
  useCreditCalculation,
  useHousingSelection,
  useInsuranceCalculation,
  useMealPlanSelection,
  useMerchSelection,
  usePatronSelection,
  usePaymentSubmit,
  usePromoCode,
} from "@/hooks/checkout"
import { dispatchPaymentError } from "@/hooks/checkout/errorDispatch"
import { useOpenCartPersistence } from "@/hooks/checkout/useOpenCartPersistence"
import { useStepProductResolver } from "@/hooks/checkout/useStepProductResolver"
import useGetPassesData from "@/hooks/useGetPassesData"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { firstIncompleteStay } from "@/lib/accommodationForm"
import { navigateBrowser } from "@/lib/browser-navigation"
import { buyerFormValidationSchema } from "@/lib/buyerFormValidation"
import { type BuyerIdentity, buildBuyerIdentity } from "@/lib/buyerIdentity"
import { buildFormZodSchema } from "@/lib/form-schema-builder"
import { trackGAAddToCart, trackGAViewItem } from "@/lib/google-analytics"
import { trackMetaAddToCart } from "@/lib/meta-pixel"
import { queryKeys } from "@/lib/query-keys"
import { getProductStrategy } from "@/strategies/ProductStrategies"
import { isPassQuantityBased } from "@/strategies/passQuantityHelper"
import type { AttendeePassState } from "@/types/Attendee"
import {
  buildCheckoutRecipientDraft,
  type CheckoutCartState,
  type CheckoutCartSummary,
  type CheckoutRecipientPassState,
  type CheckoutStep,
  canSelectRecipientProducts,
  type SelectedAccommodationItem,
  type SelectedDynamicItem,
  type SelectedPassItem,
} from "@/types/checkout"
import type { ApplicationFormSchema } from "@/types/form-schema"
import type { ProductsPass } from "@/types/Products"
import { useApplication } from "./applicationProvider"
import { useCityProvider } from "./cityProvider"
import { useDiscount } from "./discountProvider"
import { usePassesProvider } from "./passesProvider"

function selectedPassQuantity(
  product: ProductsPass,
  mode: CheckoutMode,
  editing: boolean,
) {
  if (!product.selected || (editing && product.purchased)) return 0
  const day = product.duration_type === "day"
  if (mode === CHECKOUT_MODE.SIMPLE_QUANTITY) {
    return supportsQuantitySelector(product.max_per_order) || day
      ? (product.quantity ?? 1)
      : 1
  }
  if (day) return (product.quantity ?? 1) - (product.original_quantity ?? 0)
  return isPassQuantityBased(product) ? (product.quantity ?? 1) : 1
}

interface CheckoutContextValue {
  currentStep: CheckoutStep
  availableSteps: CheckoutStep[]
  stepConfigs: TicketingStepPublic[]
  /**
   * The door this checkout is selling into. Sections below read it
   * rather than the URL: on the checkout routes the flow is a path
   * segment, not a query, so `?flow=` would find nothing there
   * (sdd/sales-flows-rediseno).
   */
  salesFlowId: string | null
  salesFlowSlug: string | null
  /**
   * The door's own coupon, insurance and contribution settings. `null`
   * until they load; payment must wait for a non-null config. The popup
   * carries same-named fields, but each flow owns its configuration, so the
   * checkout must never read those.
   */
  flowConfig: SalesFlowCheckoutConfig | null
  flowConfigError: string | null
  retryFlowConfig: () => void
  /** How that door sells. Resolved once here so no section has to ask the
   *  gathering, which cannot answer for a door that differs from it. */
  checkoutMode: CheckoutMode
  cart: CheckoutCartState
  summary: CheckoutCartSummary
  allProducts: ProductsPass[]
  productsByStepId: Map<string, ProductsPass[]>
  getProductsForStep: StepProductResolution["getProductsForStep"]
  /** Why the catalog came back empty, when it did for a reason. Lets a
   *  step say "this flow is not open to you" instead of the blank
   *  "no products" it showed for every cause alike. */
  emptyCatalogReason: string | null
  attendees: AttendeePassState[]
  isLoading: boolean
  isInitialLoading: boolean
  isSubmitting: boolean
  error: string | null
  goToStep: (step: CheckoutStep) => void
  goToNextStep: () => void
  goToPreviousStep: () => void
  togglePass: (
    attendeeId: string,
    productId: string,
    quantityOverride?: number,
    exclusivityScopeIds?: string[],
    attendeeVisibleProductIds?: string[],
  ) => void
  resetDayProduct: (attendeeId: string, productId: string) => void
  selectHousing: (productId: string, checkIn: string, checkOut: string) => void
  updateHousingQuantity: (quantity: number) => void
  clearHousing: () => void
  /** False when the housing step hides its date picker (show_dates: false) —
   * cart check-in/out are then popup defaults, not user-chosen stay dates. */
  housingDatesShown: boolean
  updateMerchQuantity: (productId: string, quantity: number) => void
  setPatronAmount: (
    productId: string,
    amount: number,
    isCustom?: boolean,
  ) => void
  clearPatron: () => void
  /** Add a meal-plan cart entry for (attendee, weekly product). `weekdayDates`
   *  are the Mon–Fri ISO dates derived by the variant from the step's
   *  template_config coverage range. The reducer seeds dailyChoices to
   *  {date: defaultKey} for every weekday (the variant passes the product's
   *  first menu option); days start unset when `defaultKey` is omitted. */
  addMealPlan: (
    attendeeId: string,
    productId: string,
    weekdayDates: string[],
    defaultKey?: string,
  ) => void
  removeMealPlan: (attendeeId: string, productId: string) => void
  setMealPlanDailyChoice: (
    attendeeId: string,
    productId: string,
    date: string,
    menuKey: string,
  ) => void
  /** Per-attendee field — synced across every meal-plan entry for the attendee. */
  setMealPlanDietaryRestriction: (attendeeId: string, value: string) => void
  /** Per-attendee field — synced across every meal-plan entry for the attendee. */
  setMealPlanSpecialRequest: (attendeeId: string, value: string) => void
  /** Put a room in the cart. The item carries the server's quote for those
   *  exact dates; nothing here re-prices it. Adding the same room for the
   *  same nights twice is a no-op. */
  addAccommodation: (item: SelectedAccommodationItem) => void
  removeAccommodation: (
    accommodationId: string,
    checkIn: string,
    checkOut: string,
  ) => void
  setAccommodationGuestCount: (
    accommodationId: string,
    checkIn: string,
    checkOut: string,
    guestCount: number,
  ) => void
  setAccommodationGuestName: (
    accommodationId: string,
    checkIn: string,
    checkOut: string,
    index: number,
    name: string,
  ) => void
  setAccommodationBookerAnswer: (
    accommodationId: string,
    checkIn: string,
    checkOut: string,
    key: string,
    value: unknown,
  ) => void
  setAccommodationGuestAnswer: (
    accommodationId: string,
    checkIn: string,
    checkOut: string,
    index: number,
    key: string,
    value: unknown,
  ) => void
  /** Copy the shared answers from the lead guest onto one occupant. */
  copyBookerAnswersToGuest: (
    accommodationId: string,
    checkIn: string,
    checkOut: string,
    index: number,
    keys: string[],
  ) => void
  /** Drop rooms booked for other dates. Called when the buyer moves the stay:
   *  their quotes were for the old nights. */
  clearAccommodationsOutsideStay: (checkIn: string, checkOut: string) => void
  applyPromoCode: (code: string) => Promise<boolean>
  clearPromoCode: () => void
  toggleInsurance: () => void
  clearCart: () => void
  canProceedToStep: (step: CheckoutStep) => boolean
  isStepComplete: (step: CheckoutStep) => boolean
  submitPayment: () => Promise<{ success: boolean; error?: string }>
  /** True when the flow renders inside the backoffice live preview, where
   *  submitPayment is inert. Flows use it to label the CTA. */
  previewMode: boolean
  /** Token to send with public reads while previewing a draft popup. */
  previewToken: string | null
  /** Which checkout this is. Steps that fetch for themselves need it: the
   *  anonymous endpoints only serve `direct` popups, and an application
   *  popup's data lives behind the logged-in portal ones. */
  submitMode: "application" | "open-ticketing"

  isEditing: boolean
  toggleEditing: (editing?: boolean) => void
  editCredit: number
  monthUpgradeCredit: number
  termsAccepted: boolean
  setTermsAccepted: (accepted: boolean) => void
  addDynamicItem: (stepType: string, item: SelectedDynamicItem) => void
  removeDynamicItem: (stepType: string, productId: string) => void
  updateDynamicQuantity: (
    stepType: string,
    productId: string,
    qty: number,
  ) => void
  buyerFormSchema: ApplicationFormSchema | null
  buyerFormDisplaySchema?: ApplicationFormSchema | null
  /** What the checkout already knows about the buyer, so the accommodation
   *  step neither asks for it nor gates on it. */
  buyerIdentity: BuyerIdentity
  buyerValues: Record<string, unknown>
  buyerErrors: Record<string, string>
  buyerGeneralError: string | null
  setBuyerField: (fieldName: string, value: unknown) => void
  isBuyerInfoComplete: boolean
  /** Names of buyer-form fields that fail the current Zod schema. Empty
   *  when the form is complete or no schema is configured. Source of
   *  truth for "where did the user miss something?" — the CartFooter's
   *  enable-and-validate flow uses it to mark fields touched and
   *  decide which step to scroll back to. */
  getBuyerInvalidFields: () => string[]
  /** Returns the step_type of the first step (in funnel order) with
   *  unmet required input. Today only buyer is gated; returns `null`
   *  when nothing's missing. */
  findFirstIncompleteStep: () => string | null
  /** Returns the step_type of the first product-bearing step the user
   *  should be sent to when the cart is empty. Prefers visited steps,
   *  else falls back to the first product step in funnel order. */
  findFirstProductStep: (visited?: Set<string>) => string | null
  /** True when at least one cartable item is present (regardless of price). */
  hasAnyCartItems: boolean
  /** Step types the user has scrolled into during this session. Updated
   *  by the funnel's IntersectionObserver. Used by the nav to paint a
   *  step amber (visited but incomplete) vs leave it neutral. */
  visitedSteps: Set<string>
  markStepVisited: (stepType: string) => void
  /** Buyer-form fields that should render their error regardless of
   *  whether the user has actually focused them. Triggered when the
   *  user presses Continuar/Pagar with incomplete data; cleared when
   *  the user edits again. */
  forcedBuyerFieldsTouched: Set<string>
  markBuyerFieldsTouched: (fieldNames: string[]) => void
  clearForcedBuyerFieldsTouched: () => void
  /** Persistent banner the funnel raises when a Continuar/Pagar attempt
   *  fails validation. Persistent until dismissed so the user doesn't
   *  lose context mid-correction. */
  checkoutToast: CheckoutToastState | null
  triggerCheckoutToast: (state: Omit<CheckoutToastState, "id">) => void
  dismissCheckoutToast: () => void
  cartUiEnabled: boolean
  editPassesEnabled: boolean
}

export interface CheckoutToastChip {
  label: string
  stepId: string
}

export interface CheckoutToastState {
  id: string
  message: string
  chips?: CheckoutToastChip[]
}

const CheckoutContext = createContext<CheckoutContextValue | null>(null)

interface CheckoutProviderProps {
  children: ReactNode
  initialStep?: CheckoutStep
  productsOverride?: ProductsPass[]
  emptyCatalogReason?: string | null
  configuredStepsOverride?: TicketingStepPublic[]
  /**
   * Which door's checkout this is.
   *
   * Steps belong to a sales flow (sdd/sales-flows-rediseno), so a portal
   * buyer accepted through a partner door must see that door's steps and
   * not the gathering's default ones. Omitted resolves the default flow,
   * which is what a single-door gathering has.
   */
  salesFlowId?: string | null
  salesFlowSlug?: string | null
  /** How that door sells. `null` while it is still being resolved, which is
   *  the same default the portal has always started from. */
  flowType?: string | null
  /** The door's buyer-facing settings when the caller already has them (the
   *  open checkout runtime ships them). Omitted, they are fetched for
   *  `salesFlowId`, or the default flow. */
  checkoutConfigOverride?: SalesFlowCheckoutConfig | null
  accountCreditOverride?: number
  validatePromoCodeOverride?: (code: string) => Promise<number | null>
  /** Optional ?coupon= entry-link code for open checkout. */
  initialPromoCode?: string | null
  submitMode?: "application" | "open-ticketing"
  submitPopupSlug?: string | null
  returnContext?: "direct" | "portal"
  buyerFormSchema?: ApplicationFormSchema | null
  buyerFormDisplaySchema?: ApplicationFormSchema | null
  initialBuyerValues?: Record<string, unknown>
  cartPersistenceEnabled?: boolean
  cartUiEnabled?: boolean
  /** When set, enables anonymous open-cart persistence (localStorage + backend upsert). */
  openCartPopupSlug?: string | null
  /** Cart id from the signed restore link (?cid=). Only relevant when openCartPopupSlug is set. */
  openCartCid?: string | null
  /** HMAC restore token (?sig=). Only relevant when openCartPopupSlug is set. */
  openCartSig?: string | null
  /** Backoffice live preview: renders the real flow for an operator, so
   *  checking out is inert. Exposed on the context so the flows can label the
   *  CTA accordingly. */
  previewMode?: boolean
  /** Preview token minted for the operator. Read-only public endpoints that
   *  serve a draft popup need it; without one they answer as they would to
   *  any anonymous visitor. */
  previewToken?: string | null
}

export function CheckoutProvider({
  children,
  initialStep = "passes",
  productsOverride,
  emptyCatalogReason = null,
  configuredStepsOverride,
  salesFlowId,
  salesFlowSlug,
  flowType = null,
  checkoutConfigOverride,
  accountCreditOverride,
  validatePromoCodeOverride,
  initialPromoCode = null,
  submitMode = "application",
  submitPopupSlug = null,
  returnContext = "direct",
  buyerFormSchema = null,
  buyerFormDisplaySchema = buyerFormSchema,
  initialBuyerValues = {},
  cartPersistenceEnabled = true,
  cartUiEnabled = true,
  openCartPopupSlug = null,
  openCartCid = null,
  openCartSig = null,
  previewMode = false,
  previewToken = null,
}: CheckoutProviderProps) {
  const { t } = useTranslation()
  const {
    attendeePasses,
    toggleProduct,
    isEditing,
    toggleEditing,
    clearSelections,
    restoreRecipientSelections,
  } = usePassesProvider()
  const { discountApplied, setDiscount, resetDiscount } = useDiscount()
  const { getRelevantApplication } = useApplication()
  const { getCity } = useCityProvider()
  const { products: queriedProducts, loading: isLoadingProducts } =
    useGetPassesData(salesFlowId, productsOverride === undefined)
  const products = productsOverride ?? queriedProducts
  const isAuthenticated = useIsAuthenticated()
  // The application of THIS door. It decides the attendees, the balance and
  // the `application_id` the payment is created against, so answering with
  // another door's would charge the wrong one (sdd/sales-flows-rediseno).
  const application = getRelevantApplication(salesFlowId)
  const city = getCity()
  const viewedCatalogRef = useRef<string | null>(null)
  const trackCatalogView = useCallback(() => {
    if (
      previewMode ||
      !city ||
      !products.some((product) => product.is_active !== false)
    )
      return
    const key = `${city.id}:${salesFlowId ?? salesFlowSlug ?? ""}`
    if (viewedCatalogRef.current === key) return
    if (trackGAViewItem({ popup: city, products }))
      viewedCatalogRef.current = key
  }, [city, products, previewMode, salesFlowId, salesFlowSlug])
  useEffect(trackCatalogView, [trackCatalogView])
  const editPassesEnabled = city?.edit_passes_enabled ?? false
  // The stored credit balance applies unconditionally (R-FE-02, R-BE-03):
  // edit_passes_enabled gates only the edit-passes in-flow UI, not credit application.
  const appCredit = accountCreditOverride ?? application?.credit ?? 0
  // The door decides how its checkout behaves, not the gathering: one that
  // takes applications can still have a door that sells directly
  // (sdd/sales-flows-rediseno slice 6).
  const checkoutPolicy = resolveFlowCheckoutPolicy(flowType)
  const cityId = city?.id ? String(city.id) : null
  const checkoutScope = `${cityId ?? ""}:${salesFlowId ?? ""}`

  const hasRestoredCheckoutRef = useRef(false)
  const previousCheckoutScopeRef = useRef(checkoutScope)
  const paymentCompleteRef = useRef(false)
  const hasRestoredStepRef = useRef(false)
  const initialCartStepRef = useRef<string | null | undefined>(undefined)
  const buyerRestoredRef = useRef(false)
  const hasFiredReleaseRef = useRef(false)
  const [pendingReleaseSettled, setPendingReleaseSettled] = useState(false)
  const pendingReleaseSettledRef = useRef(false)
  const [buyerValues, setBuyerValues] =
    useState<Record<string, unknown>>(initialBuyerValues)
  // Session identity can arrive after the runtime; keep custom answers intact.
  useEffect(() => {
    const entries = Object.entries(initialBuyerValues)
    if (!entries.length) return
    setBuyerValues((current) => {
      if (entries.every(([key, value]) => current[key] === value))
        return current
      return { ...current, ...initialBuyerValues }
    })
  }, [initialBuyerValues])
  const [buyerErrors, setBuyerErrors] = useState<Record<string, string>>({})
  const [buyerGeneralError, setBuyerGeneralError] = useState<string | null>(
    null,
  )

  const requiresFlowConfigQuery =
    checkoutConfigOverride === undefined && !!cityId && isAuthenticated
  const {
    data: queriedFlowConfig,
    isError: isFlowConfigQueryError,
    isFetching: isFetchingFlowConfig,
    refetch: refetchFlowConfig,
  } = useQuery({
    queryKey: ["sales-flow-checkout-config", cityId, salesFlowId ?? null],
    queryFn: () =>
      SalesFlowsService.getPortalCheckoutConfig({
        popupId: cityId!,
        salesFlowId: salesFlowId ?? undefined,
      }),
    enabled: requiresFlowConfigQuery,
  })
  const flowConfig =
    checkoutConfigOverride === undefined
      ? (queriedFlowConfig ?? null)
      : checkoutConfigOverride
  // Unknown settings are not an all-off config. Keep the checkout blocked
  // until the first successful response, including while retrying a failure.
  const isFlowConfigPending =
    requiresFlowConfigQuery &&
    flowConfig === null &&
    (!isFlowConfigQueryError || isFetchingFlowConfig)
  const flowConfigError =
    flowConfig === null &&
    (checkoutConfigOverride === null ||
      (requiresFlowConfigQuery && isFlowConfigQueryError))
      ? t("checkout.config_load_error")
      : null
  const retryFlowConfig = useCallback(() => {
    if (checkoutConfigOverride === null) {
      // Runtime overrides are owned by the public checkout's parent query.
      window.location.reload()
    } else {
      void refetchFlowConfig()
    }
  }, [checkoutConfigOverride, refetchFlowConfig])

  // Ticketing step configuration from API
  const { data: stepsData, isLoading: isLoadingSteps } = useQuery({
    queryKey: ["ticketing-steps-portal", cityId, salesFlowId ?? null],
    queryFn: () =>
      TicketingStepsService.listPortalTicketingSteps({
        popupId: cityId!,
        salesFlowId: salesFlowId ?? undefined,
      }),
    enabled: !configuredStepsOverride && !!cityId && isAuthenticated,
  })
  // The funnel is exactly what the organizer configured. The buyer step used
  // to be synthesized here when a popup carried no `buyer` row, which made it
  // impossible to leave out: it reappeared in checkout no matter what the step
  // config said. It is a real step now, added from the backoffice like any
  // other — a popup without one collects no buyer info.
  //
  // Normalized once here so every consumer (sections, navigation, footer,
  // first-incomplete-step, tracking) walks the same order: Review & Confirm
  // always comes last. The backend guarantees it; this guards stale caches and
  // backoffice previews.
  const rawConfiguredSteps = configuredStepsOverride ?? stepsData?.results
  const configuredSteps = useMemo(
    () => normalizeConfirmStepOrder(rawConfiguredSteps ?? []),
    [rawConfiguredSteps],
  )
  const buyerValidationSchema = buyerFormValidationSchema(
    buyerFormSchema,
    configuredSteps.some(
      (step) => step.step_type === "buyer" && step.is_enabled,
    ),
  )

  // Whether the accommodation step collects a name per guest. Read here as
  // well as in the step itself because the pay-time gate has to apply the
  // same rule from a screen where that step is not mounted.
  const accommodationRequiresGuestNames =
    (
      configuredSteps.find(
        (step) => step.template === "accommodation-booking" && step.is_enabled,
      )?.template_config as Record<string, unknown> | undefined
    )?.require_guest_names !== false

  const isBuyerInfoComplete =
    !buyerValidationSchema ||
    buildFormZodSchema(buyerValidationSchema, false).safeParse(buyerValues)
      .success

  /**
   * Who is buying, so nothing asks them for it twice.
   *
   * The accommodation step used to collect a booking contact of its own and
   * the buyer step then asked for the same email and name again. There is
   * one payer per cart, so the contact is derived from whichever of the two
   * funnels knows them: the buyer form in a direct sale, the signed-in
   * account in an application flow (which has no buyer step at all, see
   * `_direct_sale_only` in the backend's step constants).
   */
  const buyerIdentity = useMemo(
    () =>
      buildBuyerIdentity({
        buyerFormSchema,
        buyerValues,
        human: application?.human ?? null,
      }),
    [buyerFormSchema, buyerValues, application?.human],
  )

  // Returns the names of buyer-form fields that fail the current schema.
  // Returns [] when complete or when no schema is configured.
  const getBuyerInvalidFields = useCallback((): string[] => {
    if (!buyerValidationSchema) return []
    const result = buildFormZodSchema(buyerValidationSchema, false).safeParse(
      buyerValues,
    )
    if (result.success) return []
    const seen = new Set<string>()
    for (const issue of result.error.issues) {
      const fieldName =
        Array.isArray(issue.path) && issue.path.length > 0
          ? String(issue.path[0])
          : null
      if (fieldName) seen.add(fieldName)
    }
    return Array.from(seen)
  }, [buyerValidationSchema, buyerValues])

  // True while checkout settings, step configs or products are initially loading.
  // Why: when both queries are pending, availableSteps falls back to
  // ["passes", "confirm"] with default labels and the cart total reads $0,
  // producing a brief flash of a "broken" checkout before real data arrives.
  const isInitialLoading =
    isFlowConfigPending ||
    (!!cityId &&
      isAuthenticated &&
      ((configuredStepsOverride === undefined && isLoadingSteps) ||
        (productsOverride === undefined && isLoadingProducts)))

  // Step-aware product resolution (replaces hardcoded useProductCategories).
  // Each step's product list is derived from step.product_category at runtime,
  // not from a hardcoded "merch"/"housing"/"patreon" filter on the full list.
  const { productsByStepId, getProductsForStep } = useStepProductResolver(
    configuredSteps,
    products,
  )

  // Full active product list — passed to cart selection hooks so id-lookup works
  // regardless of the product's category string. The hooks do their own
  // `find(p => p.id === productId)` after the click; the array must not be
  // pre-filtered by category here.
  const allActiveProducts = useMemo(
    () => products.filter((p) => p.is_active),
    [products],
  )

  // Item selection hooks
  // With the date picker hidden the check-in/out stored in the cart are just
  // the popup's start/end dates, never user-chosen — summaries shouldn't
  // present them as stay dates.
  const housingDatesShown = useMemo(() => {
    const step = configuredSteps.find((s) => s.step_type === "housing")
    if (!step?.template_config) return true
    const cfg = step.template_config as Record<string, unknown>
    return cfg.show_dates !== false
  }, [configuredSteps])

  const housingPricePerDay = useMemo(() => {
    const step = configuredSteps.find((s) => s.step_type === "housing")
    if (!step?.template_config) return true
    const cfg = step.template_config as Record<string, unknown>
    // When the housing step hides the date picker, the per-night multiplication
    // is meaningless — force flat pricing so totals use product.price directly.
    if (!housingDatesShown) return false
    return cfg.price_per_day !== false
  }, [configuredSteps, housingDatesShown])

  const {
    housing,
    setHousing,
    selectHousing,
    updateHousingQuantity,
    clearHousing,
  } = useHousingSelection(allActiveProducts, housingPricePerDay)

  const { merch, setMerch, updateMerchQuantity } =
    useMerchSelection(allActiveProducts)

  const { patron, setPatron, setPatronAmount, clearPatron } =
    usePatronSelection(allActiveProducts)

  const {
    mealPlans: selectedMealPlans,
    setMealPlans: setSelectedMealPlans,
    addMealPlan,
    removeMealPlan,
    setMealPlanDailyChoice,
    setMealPlanDietaryRestriction,
    setMealPlanSpecialRequest,
  } = useMealPlanSelection(allActiveProducts)

  const {
    accommodations,
    setAccommodations,
    addAccommodation,
    removeAccommodation,
    setAccommodationGuestCount,
    setAccommodationGuestName,
    setAccommodationBookerAnswer,
    setAccommodationGuestAnswer,
    copyBookerAnswersToGuest,
    clearAccommodationsOutsideStay,
  } = useAccommodationSelection()

  const [insurance, setInsurance] = useState(false)
  const [termsAccepted, setTermsAccepted] = useState(false)
  const [dynamicItems, setDynamicItems] = useState<
    Record<string, SelectedDynamicItem[]>
  >({})
  // Steps the user has scrolled into during this session. Session-only —
  // no localStorage. Used purely for nav UX (paint amber when started
  // but not completed).
  const [visitedSteps, setVisitedSteps] = useState<Set<string>>(
    () => new Set<string>(),
  )
  const markStepVisited = useCallback((stepType: string) => {
    setVisitedSteps((prev) => {
      if (prev.has(stepType)) return prev
      const next = new Set(prev)
      next.add(stepType)
      return next
    })
  }, [])
  const [forcedBuyerFieldsTouched, setForcedBuyerFieldsTouched] = useState<
    Set<string>
  >(() => new Set<string>())
  const markBuyerFieldsTouched = useCallback((fieldNames: string[]) => {
    if (fieldNames.length === 0) return
    setForcedBuyerFieldsTouched((prev) => {
      let changed = false
      const next = new Set(prev)
      for (const name of fieldNames) {
        if (!next.has(name)) {
          next.add(name)
          changed = true
        }
      }
      return changed ? next : prev
    })
  }, [])
  const clearForcedBuyerFieldsTouched = useCallback(() => {
    setForcedBuyerFieldsTouched((prev) =>
      prev.size === 0 ? prev : new Set<string>(),
    )
  }, [])
  const [checkoutToast, setCheckoutToast] = useState<CheckoutToastState | null>(
    null,
  )
  const triggerCheckoutToast = useCallback(
    (state: Omit<CheckoutToastState, "id">) => {
      // Fresh id forces re-render even when the same message fires twice
      // (e.g. user re-clicks Pay with the same missing data); useful for
      // chip animations downstream.
      setCheckoutToast({ ...state, id: String(Date.now()) })
    },
    [],
  )
  const dismissCheckoutToast = useCallback(() => {
    setCheckoutToast(null)
  }, [])

  // Build selected passes from attendeePasses
  const selectedPasses = useMemo<SelectedPassItem[]>(() => {
    const passes: SelectedPassItem[] = []

    for (const attendee of attendeePasses) {
      for (const product of attendee.products) {
        if (product.selected && !(isEditing && product.purchased)) {
          const quantity = selectedPassQuantity(
            product,
            checkoutPolicy.checkoutMode,
            isEditing,
          )

          if (quantity > 0) {
            const recipientAttendee = attendee as CheckoutRecipientPassState
            const isAnonymousBuyer =
              submitMode === "open-ticketing" &&
              !recipientAttendee.recipient &&
              attendee.category === "main"
            const buyerName = [buyerValues.first_name, buyerValues.last_name]
              .filter((value): value is string => typeof value === "string")
              .join(" ")
              .trim()
            const recipient = buildCheckoutRecipientDraft(
              recipientAttendee,
              isAnonymousBuyer
                ? {
                    name: buyerName || attendee.name,
                    email:
                      typeof buyerValues.email === "string"
                        ? buyerValues.email
                        : attendee.email,
                    profileSnapshot: buyerValues,
                  }
                : {},
            )
            passes.push({
              productId: product.id,
              product,
              attendeeId: attendee.id,
              attendee,
              recipient,
              quantity,
              price: product.price * quantity,
              originalPrice: product.original_price
                ? product.original_price * quantity
                : undefined,
            })
          }
        }
      }
    }

    return passes
  }, [
    attendeePasses,
    buyerValues,
    checkoutPolicy.checkoutMode,
    isEditing,
    submitMode,
  ])

  // Step management is initialized before cart restoration so a scope reset can
  // return navigation to its first step before the new flow restores its cart.
  const {
    currentStep,
    setCurrentStep,
    availableSteps,
    goToStep: goToStepRaw,
    goToNextStep: goToNextStepRaw,
    goToPreviousStep: goToPreviousStepRaw,
    canProceedToStep: canProceedToStepFn,
    isStepComplete: isStepCompleteFn,
  } = useCheckoutSteps({
    initialStep,
    configuredSteps: configuredSteps,
    productsByStepId,
    selectedPassesCount: selectedPasses.length,
    dynamicItemsCount: Object.values(dynamicItems).flat().length,
    productIndependentItemsCount: accommodations.length,
    isEditing,
    buyerInfoComplete: isBuyerInfoComplete,
  })

  // Reset the complete checkout boundary before persistence effects restore the
  // newly selected flow. Keeping this effect above useCartPersistence prevents
  // a late reset from wiping the new flow's restored selections.
  useEffect(() => {
    if (previousCheckoutScopeRef.current === checkoutScope) return
    previousCheckoutScopeRef.current = checkoutScope

    hasRestoredCheckoutRef.current = false
    paymentCompleteRef.current = false
    buyerRestoredRef.current = false
    hasFiredReleaseRef.current = false
    pendingReleaseSettledRef.current = false
    setPendingReleaseSettled(false)
    setHousing(null)
    setAccommodations([])
    setMerch([])
    setPatron(null)
    setSelectedMealPlans([])
    setDynamicItems({})
    setInsurance(false)
    setTermsAccepted(false)
    setBuyerValues(initialBuyerValues)
    setBuyerErrors({})
    setBuyerGeneralError(null)
    setVisitedSteps(new Set())
    setForcedBuyerFieldsTouched(new Set())
    setCheckoutToast(null)
    hasRestoredStepRef.current = false
    initialCartStepRef.current = undefined
    setCurrentStep(initialStep)
  }, [
    checkoutScope,
    initialBuyerValues,
    initialStep,
    setAccommodations,
    setCurrentStep,
    setHousing,
    setMerch,
    setPatron,
    setSelectedMealPlans,
  ])

  // Ref that holds the latest selection state for cart persistence.
  // Initialized with defaults — updated to real values after all hooks run.
  const selectionStateRef = useRef<CartSelectionState>({
    selectedPasses,
    housing,
    accommodations,
    merch,
    patron,
    selectedMealPlans,
    dynamicItems: {},
    promoCode: "",
    promoCodeValid: false,
    insurance,
    currentStep: initialStep,
  })

  // Cart persistence hook (replaces debounced save + restoration effects)
  const {
    savedCart,
    saveCart,
    scheduleSave,
    clearCart: clearPersistedCart,
  } = useCartPersistence({
    enabled: cartPersistenceEnabled,
    cityId,
    salesFlowId,
    initialStep,
    products,
    checkoutMode: checkoutPolicy.checkoutMode,
    housingPricePerDay,
    selectionStateRef,
    restorationSetters: {
      setHousing,
      setAccommodations,
      setMerch,
      setPatron,
      setMealPlans: setSelectedMealPlans,
      setInsurance,
      setDynamicItems,
    },
    hasRestoredCheckoutRef,
    paymentCompleteRef,
  })

  const entryPromoCode =
    !previewMode &&
    submitMode === "open-ticketing" &&
    flowConfig?.allows_coupons
      ? initialPromoCode?.trim().toUpperCase() || null
      : null

  // Promo code hook — must run BEFORE useOpenCartPersistence so setPromoCode
  // is stable when passed as a restoration setter.
  const {
    promoCode,
    promoCodeValid,
    promoCodeDiscount,
    setPromoCode,
    applyPromoCode,
    clearPromoCode,
    promoIsLoading,
    promoError,
    setPromoError,
  } = usePromoCode({
    cityId: city?.id,
    salesFlowId,
    discountAppliedValue: discountApplied.discount_value,
    setDiscount,
    resetDiscount,
    savedCart,
    hasRestoredCheckoutRef,
    validatePromoCodeOverride,
    initialPromoCode: entryPromoCode,
    releaseSettled: pendingReleaseSettled,
  })

  // Anonymous open-cart persistence (localStorage + backend upsert).
  // Only active when openCartPopupSlug is provided (open-checkout flow).
  const openCartEnabled = !!openCartPopupSlug && !!salesFlowSlug
  const openCartBuyerEmail =
    typeof buyerValues.email === "string" ? buyerValues.email : ""

  const {
    scheduleSave: scheduleOpenCartSave,
    clearOpenCart,
    cartMetaRef: openCartMetaRef,
    flushSave: flushOpenCartSave,
    restorationPromise: openCartRestorationPromise,
  } = useOpenCartPersistence({
    popupSlug: openCartPopupSlug ?? "",
    flowSlug: salesFlowSlug ?? "",
    enabled: openCartEnabled,
    selectionStateRef,
    products,
    checkoutMode: checkoutPolicy.checkoutMode,
    housingPricePerDay,
    restorationSetters: {
      setHousing,
      setAccommodations,
      setMerch,
      setPatron,
      setMealPlans: setSelectedMealPlans,
      setInsurance,
      setDynamicItems,
      setPromoCode,
      restorePassRecipients: restoreRecipientSelections,
    },
    hasRestoredCheckoutRef,
    paymentCompleteRef,
    buyerEmail: openCartBuyerEmail,
    initialStep,
    cid: openCartCid,
    sig: openCartSig,
  })

  // Persist the buyer's "your information" fields for a same-browser reload,
  // mirroring the open cart. Backend recovery stays cart-only; this is just a
  // local convenience so a refresh doesn't wipe a half-filled form. Only for
  // open checkout — authenticated flows carry buyer data on the account.
  const buyerStorageKey = openCartPopupSlug
    ? `open-checkout-buyer:${openCartPopupSlug}:${salesFlowSlug ?? ""}`
    : null
  const previousBuyerStorageKeyRef = useRef(buyerStorageKey)
  if (previousBuyerStorageKeyRef.current !== buyerStorageKey) {
    previousBuyerStorageKeyRef.current = buyerStorageKey
    buyerRestoredRef.current = false
  }
  useEffect(() => {
    if (!buyerStorageKey || buyerRestoredRef.current) return
    buyerRestoredRef.current = true
    // A signed-link / external prefill wins — never clobber it.
    if (Object.keys(initialBuyerValues).length > 0) return
    try {
      const raw = localStorage.getItem(buyerStorageKey)
      if (!raw) return
      const parsed = JSON.parse(raw) as Record<string, unknown>
      if (parsed && typeof parsed === "object") setBuyerValues(parsed)
    } catch {
      // corrupt or unavailable storage — start fresh
    }
  }, [buyerStorageKey, initialBuyerValues])
  useEffect(() => {
    if (!buyerStorageKey) return
    if (Object.keys(buyerValues).length === 0) return
    try {
      localStorage.setItem(buyerStorageKey, JSON.stringify(buyerValues))
    } catch {
      // quota exceeded / private mode — non-fatal
    }
  }, [buyerStorageKey, buyerValues])

  const queryClient = useQueryClient()
  const router = useRouter()

  // Release-on-mount: fire the surface-appropriate pending-release endpoint
  // once per mount, AFTER the cart has been restored (hasRestoredCheckoutRef.current),
  // and BEFORE the promo re-validation runs. The pendingReleaseSettled flag/ref
  // gates usePromoCode's re-validation so coupons never flash "Invalid" before
  // the hold is freed (the circularity fix — ADR-R4/R6).
  //
  // apply-time validation #3: availability refetch target is
  //   queryKeys.checkout.runtime(slug) — the open-checkout products come via
  //   productsOverride from the runtime query in the parent component.
  //
  // apply-time validation #4: hasRestoredCheckoutRef.current is set to true
  //   inside useOpenCartPersistence's one-shot restore effect (runs after
  //   products load). We guard on it here so cartMetaRef is populated before
  //   we try to extract cid/sig.
  // biome-ignore lint/correctness/useExhaustiveDependencies: one-shot release; reads current values via refs; products.length used to re-run after restore
  useEffect(() => {
    // P5 fix: when products have not loaded yet, we cannot restore and cannot
    // release (there is no valid cid/sig yet). Settle immediately so the promo
    // field and the UI are not permanently locked. The release fires on the next
    // render once products arrive (products.length dep re-triggers).
    //
    // Note: we do NOT set hasFiredReleaseRef here so the effect can still fire
    // once products arrive — we only settle pendingReleaseSettled so the promo
    // field is unblocked even when products never load.
    if (!products.length) {
      if (!hasFiredReleaseRef.current) {
        setPendingReleaseSettled(true)
        pendingReleaseSettledRef.current = true
      }
      return
    }

    // Only fire once per mount, and only after restoration is complete.
    if (hasFiredReleaseRef.current) return
    if (!hasRestoredCheckoutRef.current) return

    // Only fire in open-cart mode or authenticated mode with an application.
    const effectiveSubmitMode = submitMode
    const slug = submitPopupSlug ?? city?.slug ?? null
    const flowSlug = salesFlowSlug
    const appId = application?.id

    if (effectiveSubmitMode !== "open-ticketing" && !appId) {
      // Nothing to release — settle immediately and mark as fired so a
      // late-arriving application (appId loading async) does not re-trigger.
      hasFiredReleaseRef.current = true
      setPendingReleaseSettled(true)
      pendingReleaseSettledRef.current = true
      return
    }

    hasFiredReleaseRef.current = true
    const releaseScope = checkoutScope

    // P1 fix: await restorationPromise before reading cartMetaRef. On the
    // signed-link path, cartMetaRef is populated inside a Promise.then() callback
    // that runs AFTER the restore effect sets hasRestoredCheckoutRef.current = true.
    // Without this await, the release effect reads null cid/sig and silently
    // skips the release, with hasFiredReleaseRef blocking retries.
    const restorationReady = openCartEnabled
      ? openCartRestorationPromise
      : Promise.resolve()

    restorationReady.then(() => {
      const releasePromise: Promise<{ released: boolean }> =
        effectiveSubmitMode === "open-ticketing" &&
        openCartEnabled &&
        slug &&
        flowSlug
          ? (() => {
              const cartId = openCartMetaRef.current.cartId ?? undefined
              const restoreToken =
                openCartMetaRef.current.restoreToken ?? undefined
              const email = openCartBuyerEmail
              // Only fire if we have a valid proof — otherwise settle immediately.
              if (!cartId || !restoreToken || !email || !email.includes("@")) {
                return Promise.resolve({ released: false })
              }
              return CheckoutService.releasePendingOpen({
                slug,
                flowSlug,
                requestBody: { cid: cartId, sig: restoreToken, email },
              })
            })()
          : appId
            ? PaymentsService.releaseMyPendingPayment({
                requestBody: { application_id: appId },
              })
            : Promise.resolve({ released: false })

      releasePromise
        .then((result) => {
          if (previousCheckoutScopeRef.current !== releaseScope) return
          if (result.released) {
            if (slug) {
              // Release succeeded — invalidate the checkout runtime so
              // stock/availability reflects the freed hold on the next render.
              queryClient.invalidateQueries({
                queryKey: queryKeys.checkout.runtime(slug, flowSlug),
              })
            }
            // The freed hold also restores application credit; refetch the
            // application so the visible balance matches the backend.
            queryClient.invalidateQueries({
              queryKey: queryKeys.applications.mine(),
            })
          }
        })
        .catch((err: unknown) => {
          if (previousCheckoutScopeRef.current !== releaseScope) return
          // Route structured errors through the existing dispatchPaymentError machinery.
          const apiBody =
            err instanceof ApiError
              ? (err.body as Record<string, unknown> | null)
              : null
          if (
            apiBody !== null &&
            typeof apiBody?.detail === "object" &&
            apiBody.detail !== null
          ) {
            const detail = apiBody.detail as {
              code?: string
              redirect_url?: string
            }
            const dispatch = dispatchPaymentError(
              detail,
              effectiveSubmitMode,
              slug,
              returnContext,
            )
            if (dispatch !== null) {
              const msg = t(dispatch.messageKey)
              if (dispatch.tone === "success") toast.success(msg)
              else toast.error(msg)
              if (dispatch.blockResubmit) paymentCompleteRef.current = true
              if (dispatch.navigate?.type === "href") {
                navigateBrowser(dispatch.navigate.url)
              } else if (dispatch.navigate?.type === "router-push") {
                router.push(dispatch.navigate.path)
              }
            }
          }
          // On 502 or unknown error: settle the gate anyway — the create-time
          // supersede backstop guards the purchase itself.
        })
        .finally(() => {
          if (previousCheckoutScopeRef.current !== releaseScope) return
          setPendingReleaseSettled(true)
          pendingReleaseSettledRef.current = true
        })
    })
  }, [products.length, checkoutScope])

  // Keep selection state ref in sync — promoCode, promoCodeValid, currentStep,
  // and dynamicItems are defined after useCartPersistence, so we update each render.
  selectionStateRef.current = {
    selectedPasses,
    housing,
    accommodations,
    merch,
    patron,
    selectedMealPlans,
    dynamicItems,
    promoCode,
    promoCodeValid,
    insurance,
    currentStep,
  }

  // Auto-save cart selections (debounced). currentStep is excluded — goToStep
  // saves immediately. scheduleSave self-guards against pre-restoration and
  // post-payment states.
  // biome-ignore lint/correctness/useExhaustiveDependencies: deps drive the save; scheduleSave reads via ref
  useEffect(() => {
    scheduleSave()
    if (openCartEnabled) scheduleOpenCartSave()
  }, [
    selectedPasses,
    housing,
    accommodations,
    merch,
    patron,
    selectedMealPlans,
    dynamicItems,
    promoCode,
    promoCodeValid,
    insurance,
    // openCartBuyerEmail included so a valid email entered after product
    // selection triggers the first anonymous save.
    openCartBuyerEmail,
    scheduleSave,
    scheduleOpenCartSave,
    openCartEnabled,
  ])

  // Credit calculations — gated by popup.edit_passes_enabled
  const { editCredit, monthUpgradeCredit } = useCreditCalculation({
    attendeePasses,
    isEditing,
    editPassesEnabled,
  })

  // Insurance calculations
  const { insurancePotentialAmount, insuranceAmount } = useInsuranceCalculation(
    {
      popup: flowConfig,
      selectedPasses,
      housing,
      merch,
      dynamicItems,
      insurance,
    },
  )

  // Defence-in-depth: take the highest discount available so the total reflects
  // it even if one of the state vectors lags (DiscountProvider's <= guard
  // rejecting an update, or usePromoCode's re-validation effect clobbering
  // promoCodeDiscount with 0 from a stale saved-cart response).
  const effectiveDiscount = Math.max(
    discountApplied.discount_value ?? 0,
    promoCodeDiscount ?? 0,
  )

  // Discount base mirrors backend `_calculate_price` (payment/crud.py): the
  // discount applies only to items where `product.discountable !== false`.
  // Patreon products are forced to `discountable=false` by the backend schema
  // validator, so the single check covers donations too.
  const discountableProductsSubtotal = useMemo(() => {
    const isNonDiscountable = (product: { discountable?: boolean | null }) =>
      product.discountable === false
    const standardPassesSubtotal = selectedPasses
      .filter((p) => !isNonDiscountable(p.product))
      .reduce((sum, p) => sum + (p.originalPrice ?? p.price), 0)
    const housingTotal =
      housing && !isNonDiscountable(housing.product) ? housing.totalPrice : 0
    const merchTotal = merch
      .filter((m) => !isNonDiscountable(m.product))
      .reduce((sum, m) => sum + m.totalPrice, 0)
    const mealPlansTotal = selectedMealPlans
      .filter((m) => m.product && !isNonDiscountable(m.product))
      .reduce((sum, m) => sum + (m.product?.price ?? 0), 0)
    // Accommodation shadow products are discountable by contract. The UI
    // carries the server quote rather than the hidden product row, so the
    // discount base comes directly from each selected stay.
    const accommodationsTotal = accommodations.reduce(
      (sum, item) => sum + item.totalPrice,
      0,
    )
    const standardDynamicSubtotal = Object.values(dynamicItems)
      .flat()
      .filter((item) => !isNonDiscountable(item.product))
      .reduce((sum, item) => sum + item.price, 0)
    return (
      standardPassesSubtotal +
      housingTotal +
      merchTotal +
      mealPlansTotal +
      accommodationsTotal +
      standardDynamicSubtotal
    )
  }, [
    selectedPasses,
    housing,
    accommodations,
    merch,
    selectedMealPlans,
    dynamicItems,
  ])

  // Non-discountable products: anything flagged `product.discountable=false`
  // (patreon products are coerced to this by the backend validator) plus the
  // patron donation amount. Charged in full alongside the discounted standard
  // subtotal.
  const nonDiscountableProductsSubtotal = useMemo(() => {
    const isNonDiscountable = (product: { discountable?: boolean | null }) =>
      product.discountable === false
    const nonDiscountablePasses = selectedPasses
      .filter((p) => isNonDiscountable(p.product))
      .reduce((sum, p) => sum + (p.originalPrice ?? p.price), 0)
    const nonDiscountableHousing =
      housing && isNonDiscountable(housing.product) ? housing.totalPrice : 0
    const nonDiscountableMerch = merch
      .filter((m) => isNonDiscountable(m.product))
      .reduce((sum, m) => sum + m.totalPrice, 0)
    const nonDiscountableMealPlans = selectedMealPlans
      .filter((m) => m.product && isNonDiscountable(m.product))
      .reduce((sum, m) => sum + (m.product?.price ?? 0), 0)
    const nonDiscountableDynamic = Object.values(dynamicItems)
      .flat()
      .filter((item) => isNonDiscountable(item.product))
      .reduce((sum, item) => sum + item.price, 0)
    return (
      nonDiscountablePasses +
      nonDiscountableHousing +
      nonDiscountableMerch +
      nonDiscountableMealPlans +
      nonDiscountableDynamic +
      (patron?.amount ?? 0)
    )
  }, [selectedPasses, housing, merch, selectedMealPlans, dynamicItems, patron])

  const discountedProductsAmount = Math.max(
    0,
    discountableProductsSubtotal * (1 - effectiveDiscount / 100),
  )

  // Mirrors backend `pre_fee_amount` (payment/crud.py:1302): post-discount
  // standard subtotal plus non-discountable items. This is the base both for
  // contribution and for the "anything left to pay" gate.
  const preFeeAmount =
    discountedProductsAmount + nonDiscountableProductsSubtotal

  // Contribution fee — derived from the flow's config (mandatory when enabled).
  // The flow is the single source of truth for the rate; there is no buyer
  // opt-in toggle. We calculate client-side from contribution_percentage
  // so the summary line renders before submit (transparency requirement).
  // Base mirrors backend: % of pre_fee_amount (post-discount standard + non
  // discountable). Zero when there is nothing being charged for products.
  const contributionAmount = useMemo<number>(() => {
    if (!flowConfig?.contribution_enabled) return 0
    if (preFeeAmount <= 0) return 0
    const pct = Number(flowConfig.contribution_percentage)
    if (Number.isNaN(pct) || pct <= 0) return 0
    return Math.round(((preFeeAmount * pct) / 100) * 100) / 100
  }, [flowConfig, preFeeAmount])

  // Cart summary
  const { summary } = useCartSummary({
    selectedPasses,
    housing,
    accommodations,
    merch,
    patron,
    mealPlans: selectedMealPlans,
    dynamicItems,
    insuranceAmount,
    contributionAmount,
    isEditing,
    editCredit,
    monthUpgradeCredit,
    appCredit,
    discountValue: effectiveDiscount,
  })

  // If discounts (group, scholarship, or coupon) drop the product subtotal to
  // $0, force the insurance toggle off so the persisted line item stops
  // counting even when the InsuranceCard is hidden.
  useEffect(() => {
    if (discountedProductsAmount <= 0 && insurance) {
      setInsurance(false)
    }
  }, [discountedProductsAmount, insurance])

  // If the cart has nothing discountable (e.g. only items flagged
  // `discountable: false`), a coupon code would land with zero effect and the
  // single-use coupons would be wasted. Drop any applied coupon so the UI
  // stays consistent with the hidden input below.
  useEffect(() => {
    // Entry coupons must survive an empty/non-discountable cart while the
    // buyer chooses products. Open-ticketing pricing ignores the coupon if
    // nothing discountable is purchased, so this cannot waste a redemption.
    if (entryPromoCode && promoCode === entryPromoCode) return
    if (discountableProductsSubtotal === 0 && (promoCodeValid || promoCode)) {
      clearPromoCode()
    }
  }, [
    discountableProductsSubtotal,
    promoCodeValid,
    promoCode,
    clearPromoCode,
    entryPromoCode,
  ])

  // Loading states
  const isLoading = promoIsLoading
  const error = flowConfigError ?? promoError

  // Restore current step from saved cart (after availableSteps is ready).
  // Uses a ref to capture the initial cart step — ignores subsequent saveCart() updates
  // that would otherwise revert user navigation.
  // Capture the initial cart step exactly once when cart data first loads
  if (
    initialCartStepRef.current === undefined &&
    hasRestoredCheckoutRef.current &&
    savedCart
  ) {
    initialCartStepRef.current = savedCart.current_step ?? null
  }

  useEffect(() => {
    if (hasRestoredStepRef.current) return
    if (initialStep === "success") return

    const stepToRestore = initialCartStepRef.current
    if (!stepToRestore) {
      // No saved step to restore — mark as done so future saveCart() updates are ignored
      if (hasRestoredCheckoutRef.current) {
        hasRestoredStepRef.current = true
      }
      return
    }

    if (
      availableSteps.length <= 1 ||
      !availableSteps.includes(stepToRestore as CheckoutStep)
    )
      return

    hasRestoredStepRef.current = true
    setCurrentStep(stepToRestore as CheckoutStep)
  }, [availableSteps, initialStep, setCurrentStep])

  // Build cart state
  const cart = useMemo<CheckoutCartState>(
    () => ({
      passes: selectedPasses,
      housing,
      accommodations,
      merch,
      patron,
      mealPlans: selectedMealPlans,
      promoCode,
      promoCodeValid,
      promoCodeDiscount,
      insurance,
      insurancePrice: insuranceAmount,
      insurancePotentialPrice: insurancePotentialAmount,
      dynamicItems,
    }),
    [
      selectedPasses,
      housing,
      accommodations,
      merch,
      patron,
      selectedMealPlans,
      promoCode,
      promoCodeValid,
      promoCodeDiscount,
      insurance,
      insuranceAmount,
      insurancePotentialAmount,
      dynamicItems,
    ],
  )

  // Validation helpers — used by CartFooter's enable-and-validate flow.
  // findFirstIncompleteStep: today only the buyer step has formal field
  // validation. Returns its step_type when its Zod schema isn't satisfied
  // and the step exists in availableSteps; otherwise null. The helper is
  // shaped so additional gated steps can join later without breaking the
  // caller (e.g. a future "require at least one ticket" rule).
  const findFirstIncompleteStep = useCallback((): string | null => {
    if (
      !isBuyerInfoComplete &&
      (availableSteps as string[]).includes("buyer")
    ) {
      return "buyer"
    }
    // Guest details for a booked room. Validated from the cart rather than
    // from the accommodation step, which may not be mounted: each room
    // carries the form its property asks, resolved by the server when it was
    // added. The rule mirrors the one the purchase enforces, so a buyer is
    // never sent back by the server for something this could have caught.
    if (
      accommodations.length > 0 &&
      (availableSteps as string[]).includes("housing") &&
      firstIncompleteStay(accommodations, {
        requireGuestNames: accommodationRequiresGuestNames,
        identity: buyerIdentity,
      })
    ) {
      return "housing"
    }
    return null
  }, [
    accommodations,
    accommodationRequiresGuestNames,
    availableSteps,
    buyerIdentity,
    isBuyerInfoComplete,
  ])

  // findFirstProductStep: pick a step to bounce the user back to when
  // the cart is empty at confirm time. Skips structural steps (buyer,
  // confirm, success) AND content-only steps (rich-text hero, FAQs,
  // gallery, youtube) — none of those let a user add items, so bouncing
  // there from "cart is empty" is a dead end. Visited steps win.
  const findFirstProductStep = useCallback(
    (visited?: Set<string>): string | null => {
      const isProductStep = (stepName: string) => {
        if (
          stepName === "buyer" ||
          stepName === "confirm" ||
          stepName === "success"
        ) {
          return false
        }
        const config = configuredSteps.find(
          (c) =>
            c.step_type === stepName ||
            (c.step_type === "tickets" && stepName === "passes"),
        )
        if (config?.template && CONTENT_ONLY_TEMPLATES.has(config.template)) {
          return false
        }
        return true
      }
      const productSteps = (availableSteps as string[]).filter(isProductStep)
      if (productSteps.length === 0) return null
      if (visited && visited.size > 0) {
        const visitedProduct = productSteps.find((s) => visited.has(s))
        if (visitedProduct) return visitedProduct
      }
      return productSteps[0]
    },
    [availableSteps, configuredSteps],
  )

  // hasAnyCartItems: mirrors CartFooter's old `canContinue` cart check,
  // surfaced on the context so CartFooter (and any future surface that
  // needs the same predicate) can read it directly instead of replicating
  // the OR-chain locally.
  const hasAnyCartItems =
    selectedPasses.length > 0 ||
    !!housing ||
    merch.length > 0 ||
    !!patron ||
    selectedMealPlans.length > 0 ||
    accommodations.length > 0 ||
    Object.values(dynamicItems).some((items) => items.length > 0)

  // Dynamic item actions
  const addDynamicItem = useCallback(
    (stepType: string, item: SelectedDynamicItem) => {
      const previousQuantity =
        (dynamicItems[stepType] ?? []).find(
          (entry) => entry.productId === item.productId,
        )?.quantity ?? 0
      if (!previewMode && item.quantity > previousQuantity && city) {
        trackCatalogView()
        trackMetaAddToCart({
          popup: city,
          product: item.product,
          quantity: item.quantity - previousQuantity,
        })
        trackGAAddToCart({
          popup: city,
          product: item.product,
          quantity: item.quantity - previousQuantity,
        })
      }
      setDynamicItems((prev) => {
        const existing = prev[stepType] ?? []
        const idx = existing.findIndex((i) => i.productId === item.productId)
        if (idx >= 0) {
          const updated = [...existing]
          updated[idx] = item
          return { ...prev, [stepType]: updated }
        }
        return { ...prev, [stepType]: [...existing, item] }
      })
    },
    [city, dynamicItems, previewMode, trackCatalogView],
  )

  const removeDynamicItem = useCallback(
    (stepType: string, productId: string) => {
      setDynamicItems((prev) => ({
        ...prev,
        [stepType]: (prev[stepType] ?? []).filter(
          (i) => i.productId !== productId,
        ),
      }))
    },
    [],
  )

  const updateDynamicQuantity = useCallback(
    (stepType: string, productId: string, qty: number) => {
      if (qty <= 0) {
        removeDynamicItem(stepType, productId)
        return
      }
      const item = (dynamicItems[stepType] ?? []).find(
        (entry) => entry.productId === productId,
      )
      if (!previewMode && item && qty > item.quantity && city) {
        trackCatalogView()
        trackMetaAddToCart({
          popup: city,
          product: item.product,
          quantity: qty - item.quantity,
        })
        trackGAAddToCart({
          popup: city,
          product: item.product,
          quantity: qty - item.quantity,
        })
      }
      setDynamicItems((prev) => {
        const existing = prev[stepType] ?? []
        return {
          ...prev,
          [stepType]: existing.map((i) =>
            i.productId === productId
              ? { ...i, quantity: qty, price: i.product.price * qty }
              : i,
          ),
        }
      })
    },
    [city, dynamicItems, previewMode, trackCatalogView, removeDynamicItem],
  )

  // Navigation (wrap hook navigation to save cart and clear error)
  const goToStep = useCallback(
    (step: CheckoutStep) => {
      saveCart()
      goToStepRaw(step)
      setPromoError(null)
    },
    [goToStepRaw, setPromoError, saveCart],
  )

  const goToNextStep = useCallback(() => {
    saveCart()
    goToNextStepRaw()
    setPromoError(null)
  }, [goToNextStepRaw, setPromoError, saveCart])

  const goToPreviousStep = useCallback(() => {
    saveCart()
    goToPreviousStepRaw()
    setPromoError(null)
  }, [goToPreviousStepRaw, setPromoError, saveCart])

  // Pass actions (delegate to passesProvider)
  const togglePass = useCallback(
    (
      attendeeId: string,
      productId: string,
      quantityOverride?: number,
      exclusivityScopeIds?: string[],
      attendeeVisibleProductIds?: string[],
    ) => {
      const attendee = attendeePasses.find((a) => a.id === attendeeId)
      const product = attendee?.products.find((p) => p.id === productId)
      if (product && attendee) {
        const overridden =
          quantityOverride !== undefined
            ? { ...product, quantity: quantityOverride }
            : product
        if (!previewMode && city && canSelectRecipientProducts(attendee)) {
          // Reuse the selection strategy, including scope and auto-promotion,
          // to report actual positive cart deltas without changing its state.
          const next = getProductStrategy(
            overridden,
            isEditing,
            checkoutPolicy.checkoutMode,
          )
            .handleSelection(
              attendeePasses,
              attendeeId,
              overridden,
              discountApplied,
              exclusivityScopeIds,
              attendeeVisibleProductIds,
            )
            .find((entry) => entry.id === attendeeId)
          for (const selected of next?.products ?? []) {
            const previous = attendee.products.find(
              (entry) => entry.id === selected.id,
            )
            const delta =
              selectedPassQuantity(
                selected,
                checkoutPolicy.checkoutMode,
                isEditing,
              ) -
              (previous
                ? selectedPassQuantity(
                    previous,
                    checkoutPolicy.checkoutMode,
                    isEditing,
                  )
                : 0)
            if (delta > 0) {
              trackCatalogView()
              trackMetaAddToCart({
                popup: city,
                product: selected,
                quantity: delta,
              })
              trackGAAddToCart({
                popup: city,
                product: selected,
                quantity: delta,
              })
            }
          }
        }
        if (
          exclusivityScopeIds !== undefined ||
          attendeeVisibleProductIds !== undefined
        ) {
          toggleProduct(
            attendeeId,
            overridden,
            exclusivityScopeIds,
            attendeeVisibleProductIds,
          )
        } else {
          toggleProduct(attendeeId, overridden)
        }
      }
    },
    [
      attendeePasses,
      city,
      toggleProduct,
      previewMode,
      isEditing,
      checkoutPolicy.checkoutMode,
      discountApplied,
      trackCatalogView,
    ],
  )

  const resetDayProduct = useCallback(
    (attendeeId: string, productId: string) => {
      const attendee = attendeePasses.find((a) => a.id === attendeeId)
      const product = attendee?.products.find((p) => p.id === productId)
      if (product) {
        const resetProduct = {
          ...product,
          quantity: product.original_quantity ?? 0,
        }
        toggleProduct(attendeeId, resetProduct)
      }
    },
    [attendeePasses, toggleProduct],
  )

  // Insurance
  const toggleInsurance = useCallback(() => {
    setInsurance((prev) => !prev)
  }, [])

  // Cart management
  const clearCart = useCallback(() => {
    clearPersistedCart()
    if (openCartEnabled) clearOpenCart()
    clearSelections()
    clearHousing()
    setAccommodations([])
    setMerch([])
    clearPatron()
    setSelectedMealPlans([])
    clearPromoCode()
    setInsurance(false)
    setDynamicItems({})
  }, [
    clearPersistedCart,
    clearOpenCart,
    openCartEnabled,
    clearSelections,
    clearHousing,
    setAccommodations,
    setMerch,
    clearPatron,
    setSelectedMealPlans,
    clearPromoCode,
  ])

  // Submit payment (consolidated via usePaymentSubmit)
  const paymentSubmission = usePaymentSubmit({
    applicationId: application?.id,
    popupId: cityId,
    popupSlug: submitPopupSlug ?? city?.slug ?? null,
    salesFlowSlug,
    appCredit,
    checkoutMode: checkoutPolicy.checkoutMode,
    attendeePasses,
    selectedPasses,
    housing,
    accommodations,
    buyerIdentity,
    merch,
    patron,
    selectedMealPlans,
    dynamicItems,
    promoCode,
    promoCodeValid,
    insurance,
    isEditing,
    toggleEditing,
    clearCart,
    setCurrentStep,
    setPromoError,
    clearPromoCode,
    paymentCompleteRef,
    submitMode,
    returnContext,
    editPassesEnabled,
    popupName: city?.name ?? null,
    popupCurrency: city?.currency ?? null,
    catalogProducts: products,
    openCartMetaRef,
    flushOpenCartSave: openCartEnabled ? flushOpenCartSave : null,
    previewMode,
    buyerData:
      submitMode === "open-ticketing"
        ? {
            email:
              typeof buyerValues.email === "string" ? buyerValues.email : "",
            firstName:
              typeof buyerValues.first_name === "string"
                ? buyerValues.first_name
                : "",
            lastName:
              typeof buyerValues.last_name === "string"
                ? buyerValues.last_name
                : "",
            formData: buyerValues,
          }
        : null,
  })
  const { submitPayment: submitResolvedPayment, isSubmitting } =
    paymentSubmission

  // Defence in depth: even a direct submit call must not create a payment
  // before the buyer has seen the flow's actual fees. Preview remains inert.
  const submitPayment = useCallback(async () => {
    if (!previewMode && flowConfig === null) {
      return {
        success: false,
        error: flowConfigError ?? t("checkout.config_loading"),
      }
    }
    return submitResolvedPayment()
  }, [previewMode, flowConfig, flowConfigError, t, submitResolvedPayment])

  const value: CheckoutContextValue = {
    checkoutMode: checkoutPolicy.checkoutMode,
    currentStep,
    availableSteps,
    stepConfigs: configuredSteps,
    salesFlowId: salesFlowId ?? null,
    salesFlowSlug: salesFlowSlug ?? null,
    flowConfig,
    flowConfigError,
    retryFlowConfig,
    cart,
    summary,
    allProducts: products,
    productsByStepId,
    emptyCatalogReason,
    getProductsForStep,
    attendees: attendeePasses,
    isLoading,
    isInitialLoading,
    isSubmitting,
    error,
    goToStep,
    goToNextStep,
    goToPreviousStep,
    togglePass,
    resetDayProduct,
    selectHousing,
    updateHousingQuantity,
    clearHousing,
    housingDatesShown,
    updateMerchQuantity,
    setPatronAmount,
    clearPatron,
    addAccommodation,
    removeAccommodation,
    setAccommodationGuestCount,
    setAccommodationGuestName,
    setAccommodationBookerAnswer,
    setAccommodationGuestAnswer,
    copyBookerAnswersToGuest,
    clearAccommodationsOutsideStay,
    addMealPlan,
    removeMealPlan,
    setMealPlanDailyChoice,
    setMealPlanDietaryRestriction,
    setMealPlanSpecialRequest,
    applyPromoCode,
    clearPromoCode,
    toggleInsurance,
    clearCart,
    canProceedToStep: canProceedToStepFn,
    isStepComplete: isStepCompleteFn,
    submitPayment,
    previewMode,
    previewToken,
    submitMode,
    isEditing,
    toggleEditing,
    editCredit,
    monthUpgradeCredit,
    termsAccepted,
    setTermsAccepted,
    addDynamicItem,
    removeDynamicItem,
    updateDynamicQuantity,
    buyerFormSchema,
    buyerFormDisplaySchema,
    buyerIdentity,
    buyerValues,
    buyerErrors,
    buyerGeneralError,
    setBuyerField: (fieldName, value) => {
      setBuyerValues((current) => ({ ...current, [fieldName]: value }))
      setBuyerErrors((current) => {
        const next = { ...current }
        delete next[fieldName]
        return next
      })
      setBuyerGeneralError(null)
    },
    isBuyerInfoComplete,
    getBuyerInvalidFields,
    findFirstIncompleteStep,
    findFirstProductStep,
    hasAnyCartItems,
    visitedSteps,
    markStepVisited,
    forcedBuyerFieldsTouched,
    markBuyerFieldsTouched,
    clearForcedBuyerFieldsTouched,
    checkoutToast,
    triggerCheckoutToast,
    dismissCheckoutToast,
    cartUiEnabled,
    editPassesEnabled,
  }

  return (
    <CheckoutContext.Provider value={value}>
      {children}
    </CheckoutContext.Provider>
  )
}

export function useCheckout(): CheckoutContextValue {
  const context = useContext(CheckoutContext)
  if (!context) {
    throw new Error("useCheckout must be used within a CheckoutProvider")
  }
  return context
}
