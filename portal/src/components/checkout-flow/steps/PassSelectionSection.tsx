"use client"

import { motion } from "framer-motion"
import {
  Baby,
  Check,
  Heart,
  Minus,
  Pencil,
  Plus,
  Sparkles,
  Ticket,
  User,
  X,
} from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { useTranslation } from "react-i18next"
import { badgeName } from "@/app/portal/[popupSlug]/passes/constants/multiuse"
import {
  getPassSelectionLayout,
  shouldDisableForPrimaryRestriction,
} from "@/checkout/passSelectionUi"
import { CHECKOUT_MODE } from "@/checkout/popupCheckoutPolicy"
import AddAttendeeButtons from "@/components/checkout-flow/shared/AddAttendeeButtons"
import {
  resolveMaxQuantity,
  supportsQuantitySelector,
} from "@/components/ui/QuantitySelector"
import { deriveProductState, type ProductSaleState } from "@/lib/product-state"
import { cn } from "@/lib/utils"
import { useApplication } from "@/providers/applicationProvider"
import { useCheckout } from "@/providers/checkoutProvider"
import { usePassesProvider } from "@/providers/passesProvider"
import type { AttendeeCategory, AttendeePassState } from "@/types/Attendee"
import {
  type CheckoutRecipientPassState,
  canSelectRecipientProducts,
  formatCurrency,
  formatPrice,
} from "@/types/checkout"
import type { ProductsPass } from "@/types/Products"

/** Smooth-scroll to an attendee card. Defers one frame so layout settles first. */
function scrollToAttendeeCard(attendeeId: string) {
  requestAnimationFrame(() => {
    const el = document.getElementById(`attendee-card-${attendeeId}`)
    el?.scrollIntoView({ behavior: "smooth", block: "center" })
  })
}

const getCategoryLabel = (category: AttendeeCategory): string => {
  return badgeName[category] || category
}

const getCategoryGroupLabel = (category: string): string => {
  if (category === "main") return "Primary Attendee"
  if (category === "spouse") return "Spouse"
  if (category === "kid" || category === "teen" || category === "baby")
    return "Family Members"
  return getCategoryLabel(category as AttendeeCategory)
}

const getCategoryIcon = (category: string) => {
  if (category === "main") return User
  if (category === "spouse") return Heart
  return Baby
}

const getCategoryColors = (category: string) => {
  if (category === "main")
    return {
      header: "bg-gray-900 text-white",
      accent: "border-gray-900",
      tab: "text-gray-900 border-gray-900",
      badge: "bg-gray-100 text-gray-800",
      icon: "text-white",
    }
  if (category === "spouse")
    return {
      header: "bg-indigo-600 text-white",
      accent: "border-indigo-600",
      tab: "text-indigo-600 border-indigo-600",
      badge: "bg-indigo-50 text-indigo-700",
      icon: "text-white",
    }
  return {
    header: "bg-amber-500 text-white",
    accent: "border-amber-500",
    tab: "text-amber-600 border-amber-500",
    badge: "bg-amber-50 text-amber-700",
    icon: "text-white",
  }
}

function SaleStateBadge({ state }: { state: ProductSaleState }) {
  if (state === "on_sale") return null
  const config: Record<
    Exclude<ProductSaleState, "on_sale">,
    { label: string; classes: string }
  > = {
    upcoming: {
      label: "UPCOMING",
      classes: "bg-blue-100 text-blue-700 border-blue-200",
    },
    ended: {
      label: "ENDED",
      classes: "bg-slate-100 text-slate-500 border-slate-200",
    },
    sold_out: {
      label: "SOLD OUT",
      classes: "bg-rose-100 text-rose-700 border-rose-200",
    },
  }
  const { label, classes } = config[state]
  return (
    <span
      className={cn(
        "px-2 py-0.5 text-[10px] font-semibold uppercase rounded tracking-wide border",
        classes,
      )}
    >
      {label}
    </span>
  )
}

const sortProductsByPriority = (a: ProductsPass, b: ProductsPass): number => {
  const getPriority = (p: ProductsPass) => {
    const dt = p.duration_type
    if (dt === "full") return 0
    if (dt === "month") return 1
    if (dt === "week") return 2
    if (dt === "day") return 3
    return 4
  }
  return getPriority(a) - getPriority(b)
}

const stripedPatternStyle = {
  backgroundImage:
    "repeating-linear-gradient(135deg, transparent, transparent 3px, rgba(0,0,0,0.07) 3px, rgba(0,0,0,0.07) 6px)",
}

export default function PassSelectionSection() {
  const { t } = useTranslation()
  const { attendeePasses, isEditing, toggleEditing } = usePassesProvider()
  const {
    editCredit,
    editPassesEnabled,
    checkoutMode,
    salesFlowId,
    togglePass,
  } = useCheckout()
  const toggleProduct = (
    attendeeId: string,
    product: ProductsPass,
    scope?: string[],
    visible?: string[],
  ) => togglePass(attendeeId, product.id, product.quantity, scope, visible)
  const { getRelevantApplication } = useApplication()
  const [focusedAttendeeId, setFocusedAttendeeId] = useState<string | null>(
    null,
  )
  const canManageAttendees =
    !isEditing && !!getRelevantApplication(salesFlowId ?? undefined)
  // Editing modifies already-purchased passes, so only offer it when the
  // attendee actually owns something. Mirrors the legacy in-flow toggle.
  const somePurchased = attendeePasses.some((a) =>
    a.products.some((p) => p.purchased),
  )
  const selectableAttendeePasses = attendeePasses.filter((attendee) =>
    canSelectRecipientProducts(attendee as CheckoutRecipientPassState),
  )

  const groupedByCategory = useMemo(() => {
    const map = new Map<string, AttendeePassState[]>()
    for (const a of selectableAttendeePasses) {
      const cat = a.category ?? ""
      if (!map.has(cat)) map.set(cat, [])
      map.get(cat)!.push(a)
    }
    // Sort: main first, then alphabetically by category key
    return [...map.entries()].sort(([a], [b]) => {
      const aIsMain = a === "main" ? 0 : 1
      const bIsMain = b === "main" ? 0 : 1
      if (aIsMain !== bIsMain) return aIsMain - bIsMain
      return a.localeCompare(b)
    })
  }, [selectableAttendeePasses])

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.35, ease: "easeOut" }}
      className="space-y-3"
    >
      {/* Edit passes toggle — in-flow, only when the popup enables pass
          editing and the attendee owns purchased passes */}
      {editPassesEnabled && somePurchased && (
        <div className="flex justify-end">
          <button
            type="button"
            onClick={() => toggleEditing()}
            aria-label={
              isEditing
                ? t("passes.cancel_pass_editing")
                : t("passes.edit_passes")
            }
            className={cn(
              "flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-medium transition-all shadow-sm active:scale-95",
              isEditing
                ? "bg-muted text-foreground hover:bg-muted/80"
                : "bg-card border border-border text-foreground hover:bg-muted",
            )}
          >
            {isEditing ? (
              <>
                <X className="w-4 h-4" />
                {t("passes.cancel_pass_editing")}
              </>
            ) : (
              <>
                <Pencil className="w-4 h-4" />
                {t("passes.edit_passes")}
              </>
            )}
          </button>
        </div>
      )}

      {/* Edit Mode Banner */}
      {isEditing && (
        <div className="bg-gradient-to-r from-blue-50 to-indigo-50 border border-primary/30 rounded-2xl p-4">
          <div className="flex items-center justify-between">
            <div>
              <p className="font-semibold text-primary">
                {t("checkout.edit_mode_title")}
              </p>
              <p className="text-sm text-primary">
                {t("checkout.edit_mode_description")}
              </p>
            </div>
            {editCredit > 0 && (
              <div className="bg-primary/20 px-3 py-1.5 rounded-lg">
                <p className="text-sm font-semibold text-primary">
                  {t("checkout.credit_label", {
                    amount: formatCurrency(editCredit),
                  })}
                </p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Toolbar: Add Family Members */}
      {canManageAttendees && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <AddAttendeeButtons
            onAttendeeAdded={setFocusedAttendeeId}
            salesFlowId={salesFlowId}
          />
        </div>
      )}

      {getPassSelectionLayout(checkoutMode) === "flat" ? (
        <SimpleQuantityVariant
          attendees={selectableAttendeePasses}
          toggleProduct={toggleProduct}
          isEditing={isEditing}
          focusedAttendeeId={focusedAttendeeId}
        />
      ) : (
        <StackedVariant
          groupedByCategory={groupedByCategory}
          allAttendees={selectableAttendeePasses}
          toggleProduct={toggleProduct}
          isEditing={isEditing}
          focusedAttendeeId={focusedAttendeeId}
        />
      )}
    </motion.div>
  )
}

// ---------------------------------------------------------------------------
// Shared variant props
// ---------------------------------------------------------------------------

interface VariantProps {
  groupedByCategory: [string, AttendeePassState[]][]
  allAttendees: AttendeePassState[]
  toggleProduct: (
    attendeeId: string,
    product: ProductsPass,
    exclusivityScopeIds?: string[],
  ) => void
  isEditing: boolean
  focusedAttendeeId?: string | null
}

function SimpleQuantityVariant({
  attendees,
  toggleProduct,
  isEditing,
  focusedAttendeeId,
}: {
  attendees: AttendeePassState[]
  toggleProduct: (
    attendeeId: string,
    product: ProductsPass,
    exclusivityScopeIds?: string[],
  ) => void
  isEditing: boolean
  focusedAttendeeId?: string | null
}) {
  useEffect(() => {
    if (focusedAttendeeId) scrollToAttendeeCard(focusedAttendeeId)
  }, [focusedAttendeeId])

  return (
    <div className="space-y-3">
      {attendees.map((attendee) => {
        const allStandardProducts = attendee.products
          .filter((product) => product.category !== "patreon")
          .sort(sortProductsByPriority)

        return (
          <div
            key={attendee.id}
            id={`attendee-card-${attendee.id}`}
            data-edgeos-part="checkout-card"
            className="overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
          >
            <div className="border-b border-border bg-muted px-5 py-3">
              <p className="text-sm font-semibold text-foreground">
                {attendee.name}
              </p>
              <p className="text-xs text-muted-foreground">
                Choose quantities directly. No attendee pass dependencies apply
                in this checkout mode.
              </p>
            </div>

            {/* Products */}
            <div className="divide-y divide-border">
              {allStandardProducts.map((product) => {
                const usesQuantity =
                  product.duration_type === "day" ||
                  supportsQuantitySelector(product.max_per_order)

                if (usesQuantity) {
                  return (
                    <QuantityPassOption
                      key={product.id}
                      product={product}
                      onQuantityChange={(quantity) =>
                        toggleProduct(attendee.id, { ...product, quantity })
                      }
                      isEditing={isEditing}
                    />
                  )
                }

                return (
                  <PassOption
                    key={product.id}
                    product={product}
                    onClick={() => toggleProduct(attendee.id, product)}
                    isEditing={isEditing}
                  />
                )
              })}
            </div>
          </div>
        )
      })}
    </div>
  )
}

// ---------------------------------------------------------------------------
// StackedVariant — one card per category, visually distinct headers
// ---------------------------------------------------------------------------

function StackedVariant({
  groupedByCategory,
  allAttendees,
  toggleProduct,
  isEditing,
  focusedAttendeeId,
}: VariantProps) {
  useEffect(() => {
    if (focusedAttendeeId) scrollToAttendeeCard(focusedAttendeeId)
  }, [focusedAttendeeId])

  return (
    <div className="space-y-3">
      {groupedByCategory.map(([category, attendees]) => {
        const colors = getCategoryColors(category)
        const Icon = getCategoryIcon(category)
        const groupLabel = getCategoryGroupLabel(category)

        return (
          <div
            key={category}
            data-edgeos-part="checkout-card"
            className="bg-card rounded-2xl shadow-sm border border-border overflow-hidden"
          >
            {/* Category Header */}
            <div className={cn("px-5 py-3", colors.header)}>
              <div className="flex items-center gap-2.5">
                <Icon className={cn("w-4 h-4", colors.icon)} />
                <span className="font-semibold text-sm">{groupLabel}</span>
                {attendees.length > 1 && (
                  <span className="ml-auto text-xs opacity-70">
                    {attendees.length} members
                  </span>
                )}
              </div>
            </div>

            {/* Attendees within this category */}
            {attendees.map((attendee, idx) => (
              <div key={attendee.id} id={`attendee-card-${attendee.id}`}>
                {attendees.length > 1 && (
                  <div className="px-5 py-2 bg-muted border-b border-border flex items-center gap-2">
                    <User className="w-3.5 h-3.5 text-muted-foreground" />
                    <span className="text-xs font-medium text-muted-foreground">
                      {attendee.name}
                    </span>
                  </div>
                )}
                <AttendeePassCardBody
                  attendee={attendee}
                  toggleProduct={toggleProduct}
                  isEditing={isEditing}
                  allAttendees={allAttendees}
                />
                {idx < attendees.length - 1 && (
                  <div className="h-px bg-border mx-5" />
                )}
              </div>
            ))}
          </div>
        )
      })}
    </div>
  )
}

// ---------------------------------------------------------------------------
// AttendeePassCardBody — shared pass list body for the legacy stacked layout
// ---------------------------------------------------------------------------

interface AttendeePassCardBodyProps {
  attendee: AttendeePassState
  toggleProduct: (
    attendeeId: string,
    product: ProductsPass,
    exclusivityScopeIds?: string[],
  ) => void
  isEditing: boolean
  allAttendees: AttendeePassState[]
}

function AttendeePassCardBody({
  attendee,
  toggleProduct,
  isEditing,
  allAttendees,
}: AttendeePassCardBodyProps) {
  const { t } = useTranslation()
  const isChild =
    attendee.category === "kid" ||
    attendee.category === "teen" ||
    attendee.category === "baby"

  const allStandardProducts = attendee.products
    .filter((product) => product.category !== "patreon")
    .sort(sortProductsByPriority)

  const standardProducts = allStandardProducts

  const fullProducts = standardProducts.filter(
    (p) => p.duration_type === "full",
  )
  const monthProducts = standardProducts.filter(
    (p) => p.duration_type === "month",
  )
  const weekProducts = standardProducts.filter(
    (p) => p.duration_type === "week",
  )
  const dayProducts = standardProducts.filter((p) => p.duration_type === "day")

  // Exclusivity scope: products in the same visual group (same duration_type).
  // This stops a "full" exclusive from clearing a "day" pass, and vice versa.
  const fullScopeIds = fullProducts.map((p) => p.id)
  const monthScopeIds = monthProducts.map((p) => p.id)
  const weekScopeIds = weekProducts.map((p) => p.id)
  const dayScopeIds = dayProducts.map((p) => p.id)

  const hasFullOrMonthSelected = attendee.products.some(
    (p) =>
      (p.duration_type === "full" || p.duration_type === "month") &&
      (p.purchased || p.selected),
  )

  const primaryHasPass = (passId: string): boolean => {
    const primary = allAttendees.find((a) => a.category === "main")
    if (!primary) return true
    const primaryProduct = primary.products.find((p) => p.id === passId)
    if (!primaryProduct) return true
    const primaryHasFullOrMonth = primary.products.some(
      (p) =>
        (p.duration_type === "full" || p.duration_type === "month") &&
        (p.purchased || p.selected),
    )
    return (
      primaryProduct.purchased ||
      primaryProduct.selected ||
      primaryHasFullOrMonth
    )
  }

  if (standardProducts.length === 0) {
    return (
      <div className="text-center py-8 text-muted-foreground text-sm">
        {t("checkout.no_passes_for_category")}
      </div>
    )
  }

  return (
    <>
      {fullProducts.length > 0 && !isChild && (
        <>
          <div className="relative px-5 py-2 bg-gradient-to-r from-gray-100 via-gray-50 to-gray-100 overflow-hidden">
            <div
              className="absolute inset-0 opacity-100"
              style={stripedPatternStyle}
            />
            <div className="relative flex items-center gap-2">
              <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                Full Passes
              </h4>
              <Sparkles className="w-3.5 h-3.5 text-amber-500" />
            </div>
          </div>
          <div className="divide-y divide-border">
            {fullProducts.map((product) => {
              const disabledForSpouse = shouldDisableForPrimaryRestriction({
                checkoutMode: CHECKOUT_MODE.PASS_SYSTEM,
                attendeeCategory: attendee.category as AttendeeCategory,
                primaryHasPass: primaryHasPass(product.id),
              })
              return (
                <PassOption
                  key={product.id}
                  product={product}
                  onClick={() =>
                    toggleProduct(attendee.id, product, fullScopeIds)
                  }
                  disabled={product.disabled || disabledForSpouse}
                  disabledReason={
                    disabledForSpouse
                      ? "Requires primary pass holder"
                      : undefined
                  }
                  isEditing={isEditing}
                />
              )
            })}
          </div>
        </>
      )}

      {monthProducts.length > 0 && !isChild && (
        <>
          <div className="relative px-5 py-2 bg-gradient-to-r from-gray-100 via-gray-50 to-gray-100 overflow-hidden">
            <div
              className="absolute inset-0 opacity-100"
              style={stripedPatternStyle}
            />
            <div className="relative flex items-center gap-2">
              <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                Month Pass
              </h4>
              <Sparkles className="w-3.5 h-3.5 text-amber-500" />
            </div>
          </div>
          <div className="divide-y divide-border">
            {monthProducts.map((product) => {
              const disabledForSpouse = shouldDisableForPrimaryRestriction({
                checkoutMode: CHECKOUT_MODE.PASS_SYSTEM,
                attendeeCategory: attendee.category as AttendeeCategory,
                primaryHasPass: primaryHasPass(product.id),
              })
              return (
                <PassOption
                  key={product.id}
                  product={product}
                  onClick={() =>
                    toggleProduct(attendee.id, product, monthScopeIds)
                  }
                  disabled={product.disabled || disabledForSpouse}
                  disabledReason={
                    disabledForSpouse
                      ? "Requires primary pass holder"
                      : undefined
                  }
                  isEditing={isEditing}
                />
              )
            })}
          </div>
        </>
      )}

      {weekProducts.length > 0 && (
        <>
          <div className="relative px-5 py-2 bg-gradient-to-r from-gray-100 via-gray-50 to-gray-100 overflow-hidden">
            <div
              className="absolute inset-0 opacity-100"
              style={stripedPatternStyle}
            />
            <h4 className="relative text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Weekly Passes
            </h4>
          </div>
          <div className="divide-y divide-border">
            {weekProducts.map((product) => {
              const disabledForSpouse = shouldDisableForPrimaryRestriction({
                checkoutMode: CHECKOUT_MODE.PASS_SYSTEM,
                attendeeCategory: attendee.category as AttendeeCategory,
                primaryHasPass: primaryHasPass(product.id),
              })
              return (
                <PassOption
                  key={product.id}
                  product={product}
                  onClick={() =>
                    toggleProduct(attendee.id, product, weekScopeIds)
                  }
                  disabled={
                    product.disabled ||
                    hasFullOrMonthSelected ||
                    disabledForSpouse
                  }
                  disabledReason={
                    disabledForSpouse
                      ? "Requires primary pass holder"
                      : undefined
                  }
                  isEditing={isEditing}
                />
              )
            })}
          </div>
        </>
      )}

      {dayProducts.length > 0 && (
        <>
          <div className="relative px-5 py-2 bg-gradient-to-r from-gray-100 via-gray-50 to-gray-100 overflow-hidden">
            <div
              className="absolute inset-0 opacity-100"
              style={stripedPatternStyle}
            />
            <h4 className="relative text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Day Passes
            </h4>
          </div>
          <div className="divide-y divide-border">
            {dayProducts.map((product) => {
              const disabledForSpouse = shouldDisableForPrimaryRestriction({
                checkoutMode: CHECKOUT_MODE.PASS_SYSTEM,
                attendeeCategory: attendee.category as AttendeeCategory,
                primaryHasPass: primaryHasPass(product.id),
              })
              return (
                <DayPassOption
                  key={product.id}
                  product={product}
                  onQuantityChange={(quantity) =>
                    toggleProduct(
                      attendee.id,
                      { ...product, quantity },
                      dayScopeIds,
                    )
                  }
                  disabled={
                    product.disabled ||
                    hasFullOrMonthSelected ||
                    disabledForSpouse
                  }
                  disabledReason={
                    disabledForSpouse
                      ? "Requires primary pass holder"
                      : undefined
                  }
                  isEditing={isEditing}
                />
              )
            })}
          </div>
        </>
      )}
    </>
  )
}

// ---------------------------------------------------------------------------
// PassOption — individual pass row (unchanged from original)
// ---------------------------------------------------------------------------

interface PassOptionProps {
  product: ProductsPass
  onClick: () => void
  disabled?: boolean
  disabledReason?: string
  isEditing?: boolean
}

function PassOption({
  product,
  onClick,
  disabled,
  disabledReason,
  isEditing,
}: PassOptionProps) {
  const { t } = useTranslation()
  const { purchased, selected } = product
  const isEditedForCredit = purchased && product.edit
  const comparePrice = product.compare_price ?? product.original_price
  const hasDiscount = comparePrice && comparePrice > product.price

  const saleState = deriveProductState(product)
  const stateBlocked = saleState !== "on_sale"
  const effectiveDisabled = disabled || stateBlocked

  const isClickable = !effectiveDisabled && (!purchased || isEditing)
  const isSelected = selected && !purchased

  if (purchased && !isEditing) {
    return (
      <div
        className="w-full px-5 py-3 flex items-center justify-between gap-4 cursor-not-allowed"
        style={{
          backgroundColor: "#f9f9f9",
          backgroundImage:
            "repeating-linear-gradient(0deg, transparent, transparent 3px, rgba(0,0,0,0.03) 3px, rgba(0,0,0,0.03) 4px)",
        }}
      >
        <div className="flex-1 min-w-0 text-left">
          <div className="flex items-center gap-2">
            <Ticket className="w-4 h-4 text-muted-foreground" />
            <span className="font-medium text-muted-foreground">
              {product.name}
            </span>
            <span className="px-2 py-0.5 bg-slate-100 text-slate-500 text-[10px] font-semibold uppercase rounded tracking-wide border border-slate-200">
              Owned
            </span>
          </div>
        </div>
      </div>
    )
  }

  if (purchased && isEditing) {
    return (
      <button
        type="button"
        onClick={onClick}
        className={cn(
          "w-full px-5 py-3 flex items-center justify-between gap-4 transition-all",
          isEditedForCredit
            ? "bg-orange-50 border-l-4 border-l-orange-400"
            : "bg-muted hover:bg-muted/80",
        )}
      >
        <div className="flex items-center gap-3 flex-1 min-w-0">
          <div
            className={cn(
              "w-5 h-5 rounded-md border-2 flex items-center justify-center shrink-0 transition-all border-dashed",
              isEditedForCredit
                ? "bg-orange-100 border-orange-400"
                : "border-muted-foreground",
            )}
          >
            {isEditedForCredit && <Check className="w-3 h-3 text-orange-600" />}
          </div>
          <div className="flex-1 min-w-0 text-left">
            <div className="flex items-center gap-2">
              <Ticket
                className={cn(
                  "w-4 h-4",
                  isEditedForCredit
                    ? "text-orange-400"
                    : "text-muted-foreground",
                )}
              />
              <span
                className={cn(
                  "font-medium",
                  isEditedForCredit
                    ? "text-orange-700 line-through"
                    : "text-foreground",
                )}
              >
                {product.name}
              </span>
              <span
                className={cn(
                  "px-2 py-0.5 text-[10px] font-semibold uppercase rounded tracking-wide border",
                  isEditedForCredit
                    ? "bg-orange-100 text-orange-700 border-orange-300"
                    : "bg-slate-100 text-slate-500 border-slate-200",
                )}
              >
                {isEditedForCredit ? "Credit" : "Owned"}
              </span>
            </div>
          </div>
        </div>
        <div className="text-right shrink-0">
          <p
            className={cn(
              "font-semibold",
              isEditedForCredit ? "text-orange-600" : "text-muted-foreground",
            )}
          >
            {isEditedForCredit
              ? `+${formatCurrency(product.price)}`
              : formatCurrency(product.price)}
          </p>
          {isEditedForCredit && (
            <p className="text-[10px] text-orange-500 font-medium">credit</p>
          )}
        </div>
      </button>
    )
  }

  return (
    <button
      type="button"
      onClick={isClickable ? onClick : undefined}
      disabled={!isClickable}
      className={cn(
        "w-full px-5 py-3 flex items-center justify-between gap-4 transition-all",
        effectiveDisabled
          ? "opacity-40 cursor-not-allowed bg-muted"
          : isSelected
            ? "bg-primary/10"
            : "hover:bg-muted",
      )}
    >
      <div className="flex items-center gap-3 flex-1 min-w-0">
        <div
          className={cn(
            "w-5 h-5 rounded-md border-2 flex items-center justify-center shrink-0 transition-all",
            isSelected
              ? "bg-primary border-primary"
              : effectiveDisabled
                ? "border-border"
                : "border-border",
          )}
        >
          {isSelected && <Check className="w-3 h-3 text-primary-foreground" />}
        </div>
        <div className="flex-1 min-w-0 text-left">
          <div className="flex items-center gap-2">
            <Ticket className="w-4 h-4 text-muted-foreground" />
            <span className="font-medium text-foreground">{product.name}</span>
            <SaleStateBadge state={saleState} />
          </div>
          {disabledReason && (
            <p className="text-xs text-amber-600 mt-1">{disabledReason}</p>
          )}
        </div>
      </div>
      <div className="text-right shrink-0">
        {hasDiscount && (
          <p className="text-xs text-muted-foreground line-through">
            {comparePrice != null ? formatCurrency(comparePrice) : ""}
          </p>
        )}
        <p
          className={cn(
            "text-foreground",
            isSelected ? "font-bold" : "font-semibold",
          )}
        >
          {formatPrice(product.price, t("common.free"))}
        </p>
      </div>
    </button>
  )
}

// ---------------------------------------------------------------------------
// DayPassOption — day pass with quantity stepper (unchanged from original)
// ---------------------------------------------------------------------------

interface DayPassOptionProps {
  product: ProductsPass
  onQuantityChange: (quantity: number) => void
  disabled?: boolean
  disabledReason?: string
  isEditing?: boolean
}

function QuantityPassOption({
  product,
  onQuantityChange,
  disabled,
  disabledReason,
  isEditing,
}: DayPassOptionProps) {
  const { t } = useTranslation()
  const { purchased } = product
  const isEditedForCredit = purchased && product.edit
  const quantity = product.quantity ?? 0
  const originalQuantity = product.original_quantity ?? 0
  const comparePrice = product.compare_price ?? product.price
  const hasDiscount = comparePrice != null && comparePrice > product.price
  const maxQuantity = resolveMaxQuantity(product)
  const isMaxReached = quantity >= maxQuantity
  const isMinReached = purchased && quantity <= originalQuantity && !isEditing
  const hasQuantity = quantity > 0

  const saleState = deriveProductState(product)
  const stateBlocked = saleState !== "on_sale"
  const effectiveDisabled = disabled || stateBlocked

  const handleIncrement = (e: React.MouseEvent) => {
    e.stopPropagation()
    if (!isMaxReached && !effectiveDisabled) onQuantityChange(quantity + 1)
  }

  const handleDecrement = (e: React.MouseEvent) => {
    e.stopPropagation()
    if (!isMinReached && quantity > 0 && !effectiveDisabled) {
      onQuantityChange(quantity - 1)
    }
  }

  if (purchased && isEditing) {
    const creditAmount = product.price * (product.quantity ?? 1)
    const handleEditClick = () => {
      onQuantityChange(isEditedForCredit ? originalQuantity : 0)
    }

    return (
      <button
        type="button"
        onClick={handleEditClick}
        className={cn(
          "w-full px-5 py-3 flex items-center justify-between gap-4 transition-all",
          isEditedForCredit
            ? "bg-orange-50 border-l-4 border-l-orange-400"
            : "bg-muted hover:bg-muted/80",
        )}
      >
        <div className="flex items-center gap-3 flex-1 min-w-0">
          <div
            className={cn(
              "w-5 h-5 rounded-md border-2 flex items-center justify-center shrink-0 transition-all border-dashed",
              isEditedForCredit
                ? "bg-orange-100 border-orange-400"
                : "border-muted-foreground",
            )}
          >
            {isEditedForCredit && <Check className="w-3 h-3 text-orange-600" />}
          </div>
          <div className="flex-1 min-w-0 text-left">
            <div className="flex items-center gap-2">
              <Ticket
                className={cn(
                  "w-4 h-4",
                  isEditedForCredit
                    ? "text-orange-400"
                    : "text-muted-foreground",
                )}
              />
              <span
                className={cn(
                  "font-medium",
                  isEditedForCredit
                    ? "text-orange-700 line-through"
                    : "text-foreground",
                )}
              >
                {product.name}
              </span>
              <span
                className={cn(
                  "px-2 py-0.5 text-[10px] font-semibold uppercase rounded tracking-wide border",
                  isEditedForCredit
                    ? "bg-orange-100 text-orange-700 border-orange-300"
                    : "bg-slate-100 text-slate-500 border-slate-200",
                )}
              >
                {isEditedForCredit ? "Credit" : "Owned"}
              </span>
            </div>
          </div>
        </div>
        <div className="text-right shrink-0">
          <p
            className={cn(
              "font-semibold",
              isEditedForCredit ? "text-orange-600" : "text-muted-foreground",
            )}
          >
            {isEditedForCredit
              ? `+${formatCurrency(creditAmount)}`
              : formatCurrency(creditAmount)}
          </p>
        </div>
      </button>
    )
  }

  return (
    <div
      className={cn(
        "px-5 py-3 flex items-center justify-between gap-4",
        effectiveDisabled ? "opacity-40" : hasQuantity ? "bg-primary/10" : "",
      )}
    >
      <div className="flex items-center gap-3 flex-1 min-w-0">
        <div className="flex items-center gap-0.5 shrink-0">
          <button
            type="button"
            onClick={handleDecrement}
            disabled={effectiveDisabled || quantity === 0 || isMinReached}
            aria-label={`Decrease ${product.name} quantity`}
            className={cn(
              "w-5 h-5 rounded flex items-center justify-center transition-all",
              effectiveDisabled || quantity === 0 || isMinReached
                ? "text-muted-foreground cursor-not-allowed"
                : "text-muted-foreground hover:text-foreground hover:bg-muted",
            )}
          >
            <Minus className="w-3.5 h-3.5" />
          </button>
          <span
            className={cn(
              "w-5 text-center font-semibold text-sm",
              hasQuantity ? "text-primary" : "text-muted-foreground",
            )}
          >
            {quantity}
          </span>
          <button
            type="button"
            onClick={handleIncrement}
            disabled={effectiveDisabled || isMaxReached}
            aria-label={`Increase ${product.name} quantity`}
            className={cn(
              "w-5 h-5 rounded flex items-center justify-center transition-all",
              effectiveDisabled || isMaxReached
                ? "text-muted-foreground cursor-not-allowed"
                : "text-muted-foreground hover:text-foreground hover:bg-muted",
            )}
          >
            <Plus className="w-3.5 h-3.5" />
          </button>
        </div>
        <div className="flex-1 min-w-0 text-left">
          <div className="flex items-center gap-2">
            <Ticket className="w-4 h-4 text-muted-foreground" />
            <span className="font-medium text-foreground">{product.name}</span>
            <SaleStateBadge state={saleState} />
          </div>
          <p className="text-sm text-muted-foreground">
            quantity-based checkout
          </p>
          {disabledReason && (
            <p className="text-xs text-amber-600 mt-1">{disabledReason}</p>
          )}
        </div>
      </div>
      <div className="text-right shrink-0">
        {hasDiscount && (
          <p className="text-xs text-muted-foreground line-through">
            {comparePrice != null ? formatCurrency(comparePrice) : ""}
          </p>
        )}
        <p
          className={cn(
            "text-foreground",
            hasQuantity ? "font-bold" : "font-semibold",
          )}
        >
          {formatPrice(product.price, t("common.free"))}
        </p>
      </div>
    </div>
  )
}

function DayPassOption({
  product,
  onQuantityChange,
  disabled,
  disabledReason,
  isEditing,
}: DayPassOptionProps) {
  const { t } = useTranslation()
  const { purchased } = product
  const isEditedForCredit = purchased && product.edit
  const quantity = product.quantity ?? 0
  const originalQuantity = product.original_quantity ?? 0
  const comparePrice = product.compare_price ?? product.price
  const hasDiscount = comparePrice != null && comparePrice > product.price

  const maxQuantity = 30
  const isMaxReached = quantity >= maxQuantity
  const isMinReached = purchased && quantity <= originalQuantity && !isEditing
  const hasQuantity = quantity > 0

  const saleState = deriveProductState(product)
  const stateBlocked = saleState !== "on_sale"
  const effectiveDisabled = disabled || stateBlocked

  const handleIncrement = (e: React.MouseEvent) => {
    e.stopPropagation()
    if (!isMaxReached && !effectiveDisabled) onQuantityChange(quantity + 1)
  }

  const handleDecrement = (e: React.MouseEvent) => {
    e.stopPropagation()
    if (!isMinReached && quantity > 0 && !effectiveDisabled)
      onQuantityChange(quantity - 1)
  }

  if (purchased && isEditing) {
    const creditAmount = product.price * (product.quantity ?? 1)
    const handleEditClick = () => {
      onQuantityChange(isEditedForCredit ? originalQuantity : 0)
    }

    return (
      <button
        type="button"
        onClick={handleEditClick}
        className={cn(
          "w-full px-5 py-3 flex items-center justify-between gap-4 transition-all",
          isEditedForCredit
            ? "bg-orange-50 border-l-4 border-l-orange-400"
            : "bg-muted hover:bg-muted/80",
        )}
      >
        <div className="flex items-center gap-3 flex-1 min-w-0">
          <div
            className={cn(
              "w-5 h-5 rounded-md border-2 flex items-center justify-center shrink-0 transition-all border-dashed",
              isEditedForCredit
                ? "bg-orange-100 border-orange-400"
                : "border-muted-foreground",
            )}
          >
            {isEditedForCredit && <Check className="w-3 h-3 text-orange-600" />}
          </div>
          <div className="flex-1 min-w-0 text-left">
            <div className="flex items-center gap-2">
              <Ticket
                className={cn(
                  "w-4 h-4",
                  isEditedForCredit
                    ? "text-orange-400"
                    : "text-muted-foreground",
                )}
              />
              <span
                className={cn(
                  "font-medium",
                  isEditedForCredit
                    ? "text-orange-700 line-through"
                    : "text-foreground",
                )}
              >
                {product.name} ({originalQuantity}{" "}
                {originalQuantity === 1 ? "day" : "days"})
              </span>
              <span
                className={cn(
                  "px-2 py-0.5 text-[10px] font-semibold uppercase rounded tracking-wide border",
                  isEditedForCredit
                    ? "bg-orange-100 text-orange-700 border-orange-300"
                    : "bg-slate-100 text-slate-500 border-slate-200",
                )}
              >
                {isEditedForCredit ? "Credit" : "Owned"}
              </span>
            </div>
          </div>
        </div>
        <div className="text-right shrink-0">
          <p
            className={cn(
              "font-semibold",
              isEditedForCredit ? "text-orange-600" : "text-muted-foreground",
            )}
          >
            {isEditedForCredit
              ? `+${formatCurrency(creditAmount)}`
              : formatCurrency(creditAmount)}
          </p>
          {isEditedForCredit && (
            <p className="text-[10px] text-orange-500 font-medium">credit</p>
          )}
        </div>
      </button>
    )
  }

  return (
    <div
      className={cn(
        "px-5 py-3 flex items-center justify-between gap-4",
        effectiveDisabled ? "opacity-40" : hasQuantity ? "bg-primary/10" : "",
      )}
    >
      <div className="flex items-center gap-3 flex-1 min-w-0">
        <div className="flex items-center gap-0.5 shrink-0">
          <button
            type="button"
            onClick={handleDecrement}
            disabled={effectiveDisabled || quantity === 0 || isMinReached}
            aria-label="Decrease day pass quantity"
            className={cn(
              "w-5 h-5 rounded flex items-center justify-center transition-all",
              effectiveDisabled || quantity === 0 || isMinReached
                ? "text-muted-foreground cursor-not-allowed"
                : "text-muted-foreground hover:text-foreground hover:bg-muted",
            )}
          >
            <Minus className="w-3.5 h-3.5" />
          </button>
          <span
            className={cn(
              "w-5 text-center font-semibold text-sm",
              hasQuantity ? "text-primary" : "text-muted-foreground",
            )}
          >
            {quantity}
          </span>
          <button
            type="button"
            onClick={handleIncrement}
            disabled={effectiveDisabled || isMaxReached}
            aria-label="Increase day pass quantity"
            className={cn(
              "w-5 h-5 rounded flex items-center justify-center transition-all",
              disabled || isMaxReached
                ? "text-muted-foreground cursor-not-allowed"
                : "text-muted-foreground hover:text-foreground hover:bg-muted",
            )}
          >
            <Plus className="w-3.5 h-3.5" />
          </button>
        </div>
        <div className="flex-1 min-w-0 text-left">
          <div className="flex items-center gap-2">
            <Ticket className="w-4 h-4 text-muted-foreground" />
            <span className="font-medium text-foreground">{product.name}</span>
            <SaleStateBadge state={saleState} />
          </div>
          <p className="text-sm text-muted-foreground">per day</p>
          {disabledReason && (
            <p className="text-xs text-amber-600 mt-1">{disabledReason}</p>
          )}
        </div>
      </div>
      <div className="text-right shrink-0">
        {hasDiscount && (
          <p className="text-xs text-muted-foreground line-through">
            {comparePrice != null ? formatCurrency(comparePrice) : ""}
          </p>
        )}
        <p
          className={cn(
            "text-foreground",
            hasQuantity ? "font-bold" : "font-semibold",
          )}
        >
          {formatPrice(product.price, t("common.free"))}
        </p>
      </div>
    </div>
  )
}
