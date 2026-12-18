import { useQuery } from "@tanstack/react-query"
import { ChevronRight, User } from "lucide-react"
import Image from "next/image"
import React, {
  type CSSProperties,
  type RefObject,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import { useTranslation } from "react-i18next"
import { TICKET_CATEGORY } from "@/checkout/popupCheckoutPolicy"
import { TicketingStepsService } from "@/client"
import {
  mealPlanProductIds,
  parseMealPlanTemplateConfig,
} from "@/components/checkout-flow/variants/mealPlanShared"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Separator } from "@/components/ui/separator"
import useAttendee from "@/hooks/useAttendee"
import { imageOptimization } from "@/lib/image-optimization"
import { deriveProductState } from "@/lib/product-state"
import { cn } from "@/lib/utils"
import { useCityProvider } from "@/providers/cityProvider"
import type { AttendeePassState, TicketEntry } from "@/types/Attendee"
import type { ProductsPass } from "@/types/Products"
import { badgeName } from "../../constants/multiuse"
import useModal from "../../hooks/useModal"
import { resolveOtherProductVisual } from "../../otherProductVisual"
import { compareByCategory } from "../../utils/categoryDisplay"
import { AttendeeModal } from "../AttendeeModal"
import OptionsMenu from "./Buttons/OptionsMenu"
import { MealPlanEditModal } from "./MealPlanEditModal"
import Product from "./Products/ProductTicket"
import PurchasedProductSheet from "./PurchasedProductSheet"
import PurchasedTicketRow from "./PurchasedTicketRow"
import QRcode from "./QRcode"

const getDurationPriority = (p: ProductsPass): number => {
  const dt = p.duration_type
  if (dt === "month") return 0
  if (dt === "full") return 1
  if (dt === "week") return 2
  if (dt === "day") return 999
  return 4
}

const sortProductsByPriority = (a: ProductsPass, b: ProductsPass): number => {
  return getDurationPriority(a) - getDurationPriority(b)
}

/** Radius of the half-circle notches punched where the perforation meets the edge. */
const NOTCH_RADIUS = 22

type TicketNotches = {
  /** Mask that cuts the notches out of the card (so any page background shows through). */
  mask: CSSProperties
  /** Border rings that redraw the card's border around each notch. */
  rings: CSSProperties[]
}

/**
 * Cuts the ticket's two notches with a CSS mask instead of painting circles in
 * a guessed page colour, so they read as real holes on any theme background
 * (solid, dark, paper texture, image). The perforation's position depends on
 * the content and the layout (horizontal on mobile, vertical on desktop), so
 * it is measured. The rings inherit the card's border, so they follow every
 * theme change (colour, width, card style) without a re-measure.
 */
function useTicketNotches(
  cardRef: RefObject<HTMLDivElement | null>,
  dividerRefs: RefObject<HTMLDivElement | null>[],
): TicketNotches | null {
  const [notches, setNotches] = useState<TicketNotches | null>(null)

  // biome-ignore lint/correctness/useExhaustiveDependencies: refs are stable
  useLayoutEffect(() => {
    const card = cardRef.current
    if (!card || typeof ResizeObserver === "undefined") return

    const measure = () => {
      // The divider for the other breakpoint is display:none (width 0).
      const divider = dividerRefs
        .map((ref) => ref.current)
        .find((el) => el && (el.offsetWidth > 0 || el.offsetHeight > 0))
      if (!divider) {
        setNotches(null)
        return
      }
      const borderLeft = card.clientLeft
      const borderTop = card.clientTop
      const vertical = divider.offsetHeight > divider.offsetWidth
      const r = NOTCH_RADIUS
      const hole = (at: string) =>
        `radial-gradient(circle at ${at}, transparent ${r}px, #000 ${r + 0.5}px)`

      // Two mask layers, each covering (a little more than) half the card and
      // carrying one hole; their union is the whole card minus the notches.
      let mask: CSSProperties
      let centers: { x: number; y: number }[]
      if (vertical) {
        const x = borderLeft + divider.offsetLeft + divider.offsetWidth / 2
        mask = {
          maskImage: `${hole(`${x}px 0`)}, ${hole(`${x}px 100%`)}`,
          maskSize: "100% 51%, 100% 51%",
          maskPosition: "top, bottom",
        }
        centers = [
          { x, y: 0 },
          { x, y: card.offsetHeight },
        ]
      } else {
        const y = borderTop + divider.offsetTop + divider.offsetHeight / 2
        mask = {
          maskImage: `${hole(`0 ${y}px`)}, ${hole(`100% ${y}px`)}`,
          maskSize: "51% 100%, 51% 100%",
          maskPosition: "left, right",
        }
        centers = [
          { x: 0, y },
          { x: card.offsetWidth, y },
        ]
      }
      mask = {
        ...mask,
        maskRepeat: "no-repeat",
        WebkitMaskImage: mask.maskImage,
        WebkitMaskSize: mask.maskSize,
        WebkitMaskPosition: mask.maskPosition,
        WebkitMaskRepeat: "no-repeat",
      }

      // Rings sit just outside each hole (content-box, border drawn outward),
      // positioned in the card's padding-box coordinates. The part outside the
      // card is clipped by the mask, leaving a half-ring that continues the
      // card's own border. Style, width and colour are inherited from the card
      // rather than measured, so a theme change restyles them immediately (a
      // borderless card style leaves them invisible).
      const rings: CSSProperties[] = centers.map(({ x, y }) => ({
        left: x - borderLeft,
        top: y - borderTop,
        width: r * 2,
        height: r * 2,
        boxSizing: "content-box",
        borderStyle: "inherit",
        borderWidth: "inherit",
        borderColor: "inherit",
        transform: "translate(-50%, -50%)",
      }))

      setNotches({ mask, rings })
    }

    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(card)
    for (const ref of dividerRefs)
      if (ref.current) observer.observe(ref.current)
    return () => observer.disconnect()
  }, [])

  return notches
}

const AttendeeTicket = ({
  attendee,
  toggleProduct,
  isDayCheckout,
  onSwitchToBuy,
  products,
  readOnly = false,
  salesFlowId,
}: {
  attendee: AttendeePassState
  toggleProduct?: (attendeeId: string, product: ProductsPass) => void
  isDayCheckout?: boolean
  onSwitchToBuy?: (attendee: AttendeePassState) => void
  products: ProductsPass[]
  readOnly?: boolean
  salesFlowId: string | null
}) => {
  const { t } = useTranslation()
  const standardProducts = attendee.products
    .filter(
      (product) =>
        product.category !== "patreon" &&
        (toggleProduct ? product.is_active !== false : true) &&
        (isDayCheckout ? product.duration_type === "day" : true),
    )
    .sort(sortProductsByPriority)
  const { getCity } = useCityProvider()
  const city = getCity()
  const { handleEdit, handleCloseModal, modal, handleDelete } = useModal()
  const { removeAttendee, editAttendee } = useAttendee()
  const hasPurchased =
    attendee.products.some((product) => product.purchased) ||
    (attendee.ticket_entries ?? []).some(
      (entry) => entry.product_category !== "patreon",
    )
  const isMainAttendee = attendee.category === "main"

  // Meal-plan editing: resolve which purchased tickets are meal-plan weeks via
  // the selected flow's meal-plan-select step config (more robust than matching
  // a configurable category string). React Query dedupes this with YourPasses.
  const popupId = city?.id ? String(city.id) : null
  const { data: queriedTicketingStepsData } = useQuery({
    queryKey: ["ticketing-steps-portal", popupId, salesFlowId],
    queryFn: () =>
      TicketingStepsService.listPortalTicketingSteps({
        popupId: popupId!,
        salesFlowId: salesFlowId!,
      }),
    enabled: !!popupId && salesFlowId !== null,
  })
  const ticketingStepsData =
    salesFlowId === null ? undefined : queriedTicketingStepsData
  const flowProducts = salesFlowId === null ? [] : products
  const mealPlanStep = (ticketingStepsData?.results ?? []).find(
    (s) => s.template === "meal-plan-select",
  )
  const mealPlanTemplateConfig = mealPlanStep?.template_config ?? null
  const mealPlanIds = useMemo(
    () => mealPlanProductIds(mealPlanTemplateConfig),
    [mealPlanTemplateConfig],
  )

  // Resolve each meal-plan product so we can (a) apply the same per-week lock
  // rule the modal uses (deriveProductState === "ended") and (b) order the weeks
  // chronologically. coverageStart comes from the meal-plan-select step config.
  const mealPlanInfoById = useMemo(() => {
    const { sections } = parseMealPlanTemplateConfig(
      mealPlanTemplateConfig,
      flowProducts,
    )
    const map = new Map<
      string,
      { product: ProductsPass; coverageStart: string }
    >()
    for (const section of sections) {
      for (const p of section.products) {
        map.set(p.id, { product: p.product, coverageStart: p.coverageStart })
      }
    }
    return map
  }, [flowProducts, mealPlanTemplateConfig])

  const isMealPlanEntryEditable = (entry: TicketEntry): boolean => {
    const product = mealPlanInfoById.get(entry.product_id)?.product
    if (!product) return false
    return deriveProductState(product) !== "ended"
  }

  const [editingEntryId, setEditingEntryId] = useState<string | null>(null)

  // The purchase whose detail sheet is open. Rows stay closed in the list so
  // a long description or a booked stay never stretches the ticket.
  const [selectedEntryId, setSelectedEntryId] = useState<string | null>(null)

  const ticketImageUrl = (entry: TicketEntry): string | null =>
    resolveOtherProductVisual(
      { id: entry.product_id, category: entry.product_category ?? "" },
      ticketingStepsData?.results ?? [],
      [{ id: entry.product_id, image_url: entry.product_image_url }],
    ).imageUrl

  // Used by buy mode <Product> components to disable day/week tickets when a
  // monthly pass is selected/purchased (buy-mode logic is out of scope here).
  const hasMonthPurchased = attendee.products.some(
    (product) =>
      (product.duration_type === "month" || product.duration_type === "full") &&
      (product.purchased || product.selected),
  )

  // LEGACY: application.local_resident was removed from API
  const isLocalResident = false

  // All ticket products go into commonProducts (local categories no longer exist)
  const localProducts: ProductsPass[] = []
  const commonProducts = standardProducts.filter(
    (p) => p.category === TICKET_CATEGORY,
  )

  // Ticket entries for view mode: exclude patreon, sort by category order.
  // Within meal-plan weeks (same category) order chronologically by coverage
  // start so editing a week never reshuffles the list (the API may return the
  // just-edited row last).
  const ticketEntries = [...(attendee.ticket_entries ?? [])]
    .filter((e) => e.product_category !== "patreon")
    .sort((a, b) => {
      const byCategory = compareByCategory(a, b)
      if (byCategory !== 0) return byCategory
      const aStart = mealPlanInfoById.get(a.product_id)?.coverageStart
      const bStart = mealPlanInfoById.get(b.product_id)?.coverageStart
      if (aStart && bStart) return aStart.localeCompare(bStart)
      return 0
    })

  // Purchased meal-plan tickets (any week of the plan). The edit button on each
  // such row opens a single modal that edits all of this attendee's weeks.
  const mealPlanEntries = ticketEntries.filter((e) =>
    mealPlanIds.has(e.product_id),
  )

  const selectedEntry =
    ticketEntries.find((e) => e.id === selectedEntryId) ?? null

  // Inline QR modal state — drives the shared <QRcode> modal at bottom of file.
  // Tracks lastScanAt alongside the code so the modal can flag already-used QRs.
  const [activeTicket, setActiveTicket] = useState<{
    code: string
    lastScanAt: string | null
  } | null>(null)

  // Collapsible open states
  const defaultLocalOpen = isLocalResident ? localProducts.length > 0 : false
  const defaultCommonOpen = isLocalResident ? localProducts.length === 0 : true
  const [localOpen, setLocalOpen] = useState(defaultLocalOpen)
  const [commonOpen, setCommonOpen] = useState(defaultCommonOpen)

  const handleEditAttendee = () => {
    handleEdit(attendee)
  }

  const handleSubmit = async (data: AttendeePassState) => {
    try {
      if (modal.isDelete) {
        await removeAttendee(attendee.id ?? "")
      } else {
        await editAttendee(attendee.id ?? "", {
          name: data.name ?? "",
          email: data.email ?? "",
          gender: data.gender ?? "",
          additional_data: data.additional_data,
        })
      }
    } catch (_error) {
      // The error is already handled in useAttendee with a toast; we only make sure the modal closes
    } finally {
      handleCloseModal()
    }
  }

  const handleRemoveAttendee = () => {
    handleDelete(attendee)
  }

  const cardRef = useRef<HTMLDivElement>(null)
  const mobileDividerRef = useRef<HTMLDivElement>(null)
  const desktopDividerRef = useRef<HTMLDivElement>(null)
  const notches = useTicketNotches(cardRef, [
    mobileDividerRef,
    desktopDividerRef,
  ])

  return (
    <div className="relative h-full w-full">
      {/* The mask clips the card's own box-shadow, so once notched the
          theme's card shadow is redrawn here as a drop-shadow that follows
          the cut-outs (see `.portal-ticket-shadow` in globals.css). */}
      <div
        className="portal-ticket-shadow w-full h-full"
        data-notched={notches ? "" : undefined}
      >
        <div
          ref={cardRef}
          data-edgeos-part="card"
          style={notches?.mask}
          className="portal-theme-card relative w-full rounded-[var(--border-radius)] border border-border h-full lg:grid lg:grid-cols-[minmax(0,1fr)_2px_minmax(0,2fr)] bg-card"
        >
          {notches?.rings.map((ring, i) => (
            <div
              key={i}
              aria-hidden
              className="pointer-events-none absolute z-20 rounded-full"
              style={ring}
            />
          ))}
          {/* Left panel - City & Attendee info */}
          <div className="relative flex flex-col p-6 overflow-hidden h-full min-h-[160px]">
            <div className="absolute inset-0 z-0 overflow-hidden rounded-t-[var(--border-radius)] lg:rounded-l-[var(--border-radius)] lg:rounded-tr-none">
              {city?.image_url && (
                <Image
                  src={city.image_url}
                  alt=""
                  fill
                  sizes="(max-width: 1024px) 100vw, 33vw"
                  className="object-cover object-top"
                  {...imageOptimization(city.image_url)}
                />
              )}
              {/* White fade over the photo, same gradient as before. */}
              <div
                className="absolute inset-0"
                style={{
                  background:
                    "linear-gradient(0deg, transparent, rgba(255, 255, 255, 0.8) 20%, rgb(255, 255, 255) 90%)",
                }}
              />
            </div>
            <div className="relative z-10 h-full flex flex-col justify-between">
              <div className="flex justify-between items-start">
                <div>
                  <h2 className="text-xl font-bold text-pass-title">
                    {city?.name}
                  </h2>
                  <p className="text-pass-text text-sm mt-1 lg:mt-2">
                    {attendee.name}
                  </p>
                  <div className="flex items-center gap-2 mt-0.5 lg:mt-1 text-pass-text text-sm">
                    <User className="w-3 h-3" />
                    <span>
                      {(badgeName as Record<string, string>)[
                        attendee.category ?? ""
                      ] || attendee.category}
                    </span>
                  </div>
                </div>
                {!readOnly && !isMainAttendee && (
                  <OptionsMenu
                    onEdit={handleEditAttendee}
                    onDelete={hasPurchased ? undefined : handleRemoveAttendee}
                    className="lg:hidden"
                  />
                )}
              </div>
            </div>
          </div>

          {/* Perforation: horizontal on mobile, vertical on desktop. The
              notches at its ends are cut out by useTicketNotches. */}
          <div
            ref={mobileDividerRef}
            className="lg:hidden border-b-2 border-dashed border-border w-full"
          />
          <div
            ref={desktopDividerRef}
            className="hidden lg:block border-r-2 border-dashed border-border self-stretch"
          />

          {/* Right panel */}
          <div
            className={cn(
              "relative flex flex-col gap-2 lg:pr-10 lg:min-h-[200px]",
              !toggleProduct && !hasPurchased
                ? "items-center justify-center text-center py-4 px-5 lg:p-8"
                : "items-start justify-start p-5 lg:p-8",
            )}
          >
            {/* Options menu - desktop only */}
            {!readOnly && !hasPurchased && !isMainAttendee && (
              <OptionsMenu
                onEdit={handleEditAttendee}
                onDelete={handleRemoveAttendee}
                className="absolute top-6 right-6 hidden lg:flex"
              />
            )}

            {standardProducts.length === 0 && !hasPurchased ? (
              <p className="text-sm font-medium text-muted-foreground">
                {t("passes.coming_soon")}
              </p>
            ) : !toggleProduct && !hasPurchased ? (
              /* View mode - no purchased passes */
              <p className="text-pass-text max-w-xs lg:max-w-sm leading-relaxed">
                {t("passes.no_passes_yet_prefix", { city: city?.name })}{" "}
                {!readOnly && onSwitchToBuy && (
                  <>
                    <button
                      type="button"
                      onClick={() => onSwitchToBuy(attendee)}
                      className="font-bold text-pass-title hover:underline cursor-pointer"
                    >
                      {t("passes.buy_passes")}
                    </button>{" "}
                  </>
                )}
                {t("passes.no_passes_yet_suffix")}
              </p>
            ) : !toggleProduct && hasPurchased ? (
              /* View mode - with purchased passes - flat list by category + inline QR */
              <div className="w-full">
                {ticketEntries.map((entry, idx) => {
                  const canEditMealPlan =
                    !readOnly &&
                    mealPlanIds.has(entry.product_id) &&
                    isMealPlanEntryEditable(entry)
                  return (
                    <div
                      key={entry.id}
                      className={cn(
                        idx !== ticketEntries.length - 1 &&
                          "border-b border-dotted border-border",
                      )}
                    >
                      <PurchasedTicketRow
                        entry={entry}
                        imageUrl={ticketImageUrl(entry)}
                        onOpen={() => setSelectedEntryId(entry.id)}
                        onEditMealPlan={
                          canEditMealPlan
                            ? () => setEditingEntryId(entry.id)
                            : undefined
                        }
                        onShowQr={
                          entry.requires_check_in === true
                            ? () =>
                                setActiveTicket({
                                  code: entry.check_in_code,
                                  lastScanAt: entry.last_scan_at ?? null,
                                })
                            : undefined
                        }
                      />
                    </div>
                  )
                })}
                <QRcode
                  check_in_code={activeTicket?.code ?? ""}
                  lastScanAt={activeTicket?.lastScanAt ?? null}
                  isOpen={activeTicket !== null}
                  onOpenChange={(open) => {
                    if (!open) setActiveTicket(null)
                  }}
                />
                <PurchasedProductSheet
                  entry={selectedEntry}
                  imageUrl={
                    selectedEntry ? ticketImageUrl(selectedEntry) : null
                  }
                  attendeeName={attendee.name}
                  onClose={() => setSelectedEntryId(null)}
                />
              </div>
            ) : (
              /* Buy mode - collapsible sections */
              <div className="flex flex-col gap-3 w-full">
                {localProducts.length > 0 && (
                  <Collapsible
                    open={localOpen}
                    onOpenChange={setLocalOpen}
                    className="space-y-2"
                  >
                    <CollapsibleTrigger
                      className="w-full bg-accent rounded-md"
                      aria-label={t("passes.toggle_local_tickets")}
                    >
                      <div className="flex justify-between items-center p-3">
                        <div className="flex items-center gap-2">
                          <ChevronRight
                            className={cn(
                              "h-4 w-4 transition-transform duration-200",
                              localOpen && "transform rotate-90",
                            )}
                          />
                          <span className="font-medium">
                            {t("passes.latam_citizens")}
                          </span>
                        </div>
                      </div>
                    </CollapsibleTrigger>
                    <CollapsibleContent className="transition-all duration-100 ease-in-out data-[state=closed]:animate-slideUp data-[state=open]:animate-slideDown">
                      <div className="flex flex-col gap-2">
                        {localProducts.map((product, index) => {
                          const hasDayInCommon = localProducts.some(
                            (p) => p.duration_type === "day",
                          )
                          const firstDayIndexCommon = localProducts.findIndex(
                            (p) => p.duration_type === "day",
                          )

                          return (
                            <React.Fragment
                              key={`${product.id}-${attendee.id}`}
                            >
                              {index === firstDayIndexCommon &&
                                hasDayInCommon &&
                                !isDayCheckout && (
                                  <Separator className="my-1" />
                                )}
                              <Product
                                product={product}
                                defaultDisabled={!toggleProduct}
                                hasMonthPurchased={hasMonthPurchased}
                                onClick={
                                  toggleProduct
                                    ? (attendeeId, product) =>
                                        toggleProduct(attendeeId ?? "", product)
                                    : () => {}
                                }
                              />
                              {product.duration_type === "month" && (
                                <Separator className="my-1" />
                              )}
                            </React.Fragment>
                          )
                        })}
                      </div>
                      <p className="text-sm font-medium text-muted-foreground text-right mt-2">
                        {t("passes.id_required")}
                      </p>
                    </CollapsibleContent>
                  </Collapsible>
                )}

                {commonProducts.length > 0 && (
                  <Collapsible
                    open={commonOpen}
                    onOpenChange={setCommonOpen}
                    className="space-y-2"
                  >
                    <CollapsibleTrigger
                      className="w-full bg-accent rounded-md"
                      aria-label={t("passes.toggle_common_tickets")}
                    >
                      <div className="flex justify-between items-center p-3">
                        <div className="flex items-center gap-2">
                          <ChevronRight
                            className={cn(
                              "h-4 w-4 transition-transform duration-200",
                              commonOpen && "transform rotate-90",
                            )}
                          />
                          <span className="font-medium">
                            {t("passes.standard")}
                          </span>
                        </div>
                      </div>
                    </CollapsibleTrigger>
                    <CollapsibleContent className="transition-all duration-100 ease-in-out data-[state=closed]:animate-slideUp data-[state=open]:animate-slideDown">
                      <div className="flex flex-col gap-2">
                        {(() => {
                          const hasDayInCommon = commonProducts.some(
                            (p) => p.duration_type === "day",
                          )
                          const firstDayIndexCommon = commonProducts.findIndex(
                            (p) => p.duration_type === "day",
                          )
                          return commonProducts.map((product, index) => (
                            <React.Fragment
                              key={`${product.id}-${attendee.id}`}
                            >
                              {index === firstDayIndexCommon &&
                                hasDayInCommon &&
                                !isDayCheckout && (
                                  <Separator className="my-1" />
                                )}
                              <Product
                                product={product}
                                defaultDisabled={!toggleProduct}
                                hasMonthPurchased={hasMonthPurchased}
                                onClick={
                                  toggleProduct
                                    ? (attendeeId, product) =>
                                        toggleProduct(attendeeId ?? "", product)
                                    : () => {}
                                }
                              />
                              {product.duration_type === "month" && (
                                <Separator className="my-1" />
                              )}
                            </React.Fragment>
                          ))
                        })()}
                      </div>
                    </CollapsibleContent>
                  </Collapsible>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      {modal.isOpen && modal.category && (
        <AttendeeModal
          open={modal.isOpen}
          onClose={handleCloseModal}
          onSubmit={handleSubmit}
          category={modal.category}
          editingAttendee={modal.editingAttendee}
          isDelete={modal.isDelete}
        />
      )}

      {editingEntryId && (
        <MealPlanEditModal
          open={!!editingEntryId}
          onClose={() => setEditingEntryId(null)}
          attendee={attendee}
          mealPlanEntries={mealPlanEntries.filter(
            (e) => e.id === editingEntryId,
          )}
          templateConfig={mealPlanTemplateConfig}
          products={flowProducts}
        />
      )}
    </div>
  )
}

export default AttendeeTicket
