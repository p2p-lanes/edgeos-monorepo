"use client"

import {
  Building2,
  Calendar,
  Check,
  ChevronLeft,
  ChevronRight,
  Home,
} from "lucide-react"
import Image from "next/image"
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { ProductInfoNote } from "@/components/checkout-flow/shared/ProductInfoNote"
import { Button } from "@/components/ui/button"
import ExpandableDescription from "@/components/ui/ExpandableDescription"
import QuantitySelector, {
  supportsQuantitySelector,
} from "@/components/ui/QuantitySelector"
import { imageOptimization } from "@/lib/image-optimization"
import { getProductAvailability } from "@/lib/product-availability"
import { cn } from "@/lib/utils"
import { useCheckout } from "@/providers/checkoutProvider"
import { useCityProvider } from "@/providers/cityProvider"
import {
  calculateNights,
  formatCheckoutDate,
  formatCurrency,
} from "@/types/checkout"
import type { ProductsPass } from "@/types/Products"
import type { VariantProps } from "../registries/variantRegistry"
import { SaleStateBadge } from "./saleStateBadge"
import { LightboxOverlay } from "./VariantImageGallery"

/* ── Section types & helpers ─────────────────────────────── */

interface TemplateSection {
  key: string
  label: string
  order: number
  product_ids: string[]
  description?: string
  image_url?: string
}

function parseSections(
  templateConfig: VariantProps["templateConfig"],
): TemplateSection[] {
  const raw = templateConfig?.sections
  if (!Array.isArray(raw) || raw.length === 0) return []
  return [...(raw as TemplateSection[])].sort((a, b) => a.order - b.order)
}

interface SectionGroup {
  section: TemplateSection
  products: ProductsPass[]
}

function buildHousingSectionGroups(
  products: ProductsPass[],
  sections: TemplateSection[],
): SectionGroup[] {
  if (sections.length === 0) {
    return [
      {
        section: { key: "__all", label: "", order: 0, product_ids: [] },
        products,
      },
    ]
  }

  const productMap = new Map(products.map((p) => [p.id, p]))

  return sections
    .map((section) => ({
      section,
      products: section.product_ids
        .map((id) => productMap.get(id))
        .filter(Boolean) as ProductsPass[],
    }))
    .filter((g) => g.products.length > 0)
}

function formatDateInput(date: Date): string {
  // Local calendar components, NOT toISOString(): these Dates are local
  // midnights (see parseDate), and the UTC rendering of a local midnight
  // falls on the previous day anywhere east of UTC.
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, "0")
  const d = String(date.getDate()).padStart(2, "0")
  return `${y}-${m}-${d}`
}

function parseDate(dateStr: string): Date {
  const ymd = dateStr.split("T")[0]
  return new Date(`${ymd}T00:00:00`)
}

/* ── Shared date picker section ───────────────────────────── */

function DatePickerSection({
  checkIn,
  checkOut,
  popupStart,
  popupEnd,
  nights,
  pricePerDay,
  onCheckInChange,
  onCheckOutChange,
}: {
  checkIn: Date
  checkOut: Date
  popupStart: Date
  popupEnd: Date
  nights: number
  pricePerDay: boolean
  onCheckInChange: (date: Date) => void
  onCheckOutChange: (date: Date) => void
}) {
  return (
    <div
      data-edgeos-part="checkout-card"
      className="bg-checkout-card-bg rounded-2xl shadow-sm border border-border p-4 overflow-hidden"
    >
      <div className="flex items-center gap-2 mb-3">
        <Calendar className="w-4 h-4 text-muted-foreground shrink-0" />
        <span className="text-sm font-medium text-foreground">
          {pricePerDay ? `${nights} night${nights !== 1 ? "s" : ""}: ` : ""}
          {formatCheckoutDate(formatDateInput(checkIn))} -{" "}
          {formatCheckoutDate(formatDateInput(checkOut))}
        </span>
      </div>
      <div className="flex flex-col sm:flex-row gap-2 sm:gap-3">
        <div className="flex-1 min-w-0">
          <label
            htmlFor="checkin-date"
            className="block text-xs text-muted-foreground mb-1 sm:hidden"
          >
            Check-in
          </label>
          <input
            id="checkin-date"
            type="date"
            value={formatDateInput(checkIn)}
            min={formatDateInput(popupStart)}
            max={formatDateInput(checkOut)}
            onChange={(e) => onCheckInChange(parseDate(e.target.value))}
            className="w-full px-3 py-2 border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          />
        </div>
        <span className="hidden sm:block self-center text-muted-foreground">
          to
        </span>
        <div className="flex-1 min-w-0">
          <label
            htmlFor="checkout-date"
            className="block text-xs text-muted-foreground mb-1 sm:hidden"
          >
            Check-out
          </label>
          <input
            id="checkout-date"
            type="date"
            value={formatDateInput(checkOut)}
            min={formatDateInput(checkIn)}
            max={formatDateInput(popupEnd)}
            onChange={(e) => onCheckOutChange(parseDate(e.target.value))}
            className="w-full px-3 py-2 border border-border rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          />
        </div>
      </div>
    </div>
  )
}

/* ── Card props shared by both variants ───────────────────── */

interface CardListProps {
  groups: SectionGroup[]
  nights: number
  pricePerDay: boolean
  selectedProductId: string | null
  onProductSelect: (productId: string) => void
  getQuantity: (productId: string) => number
  onIncrement: (productId: string) => void
  onDecrement: (productId: string) => void
  onSkip?: () => void
}

/* ── Section header ──────────────────────────────────────── */

function SectionHeader({ section }: { section: TemplateSection }) {
  const hasImage = !!section.image_url
  const hasDescription = !!section.description
  return (
    <div className="flex flex-col gap-2 pb-1">
      <div className="flex items-center gap-2">
        {hasImage ? (
          <div className="relative w-8 h-8 rounded-md overflow-hidden bg-muted shrink-0">
            <Image
              src={section.image_url!}
              alt={section.label || ""}
              fill
              sizes="32px"
              className="object-cover"
              {...imageOptimization(section.image_url!)}
            />
          </div>
        ) : (
          <Building2 className="w-4 h-4 text-muted-foreground shrink-0" />
        )}
        <h3 className="text-sm font-semibold text-foreground">
          {section.label}
        </h3>
      </div>
      {hasDescription && (
        <ExpandableDescription
          text={section.description!}
          clamp={2}
          className="text-xs text-muted-foreground leading-relaxed"
        />
      )}
    </div>
  )
}

/* ── Selectable card shell ───────────────────────────────── */

/**
 * Card-level select target rendered as a div with button semantics instead
 * of a native <button>: these cards contain interactive children (carousel
 * arrows, quantity steppers, "See more") and nesting buttons is invalid
 * HTML — React logs hydration errors for it. All inner controls call
 * stopPropagation, so card activation only fires on the surface itself.
 */
function SelectableCard({
  disabled,
  onActivate,
  className,
  children,
}: {
  disabled: boolean
  onActivate: () => void
  className?: string
  children: ReactNode
}) {
  return (
    // biome-ignore lint/a11y/useSemanticElements: a native <button> cannot contain the card's inner buttons
    <div
      role="button"
      tabIndex={disabled ? -1 : 0}
      aria-disabled={disabled || undefined}
      onClick={() => {
        if (!disabled) onActivate()
      }}
      onKeyDown={(e) => {
        // Only when the card surface itself is focused — inner controls
        // own their keyboard behavior.
        if (disabled || e.target !== e.currentTarget) return
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault()
          onActivate()
        }
      }}
      className={cn(!disabled && "cursor-pointer", className)}
    >
      {children}
    </div>
  )
}

/* ── Compact card row (single product) ───────────────────── */

function CompactCard({
  product,
  nights,
  pricePerDay,
  isSelected,
  quantity,
  onSelect,
  onIncrement,
  onDecrement,
}: {
  product: ProductsPass
  nights: number
  pricePerDay: boolean
  isSelected: boolean
  quantity: number
  onSelect: () => void
  onIncrement: () => void
  onDecrement: () => void
}) {
  const totalPrice = pricePerDay ? product.price * nights : product.price
  const compareTotal = product.compare_price
    ? pricePerDay
      ? product.compare_price * nights
      : product.compare_price
    : null
  const supportsQty = supportsQuantitySelector(product.max_per_order)
  const {
    state,
    canSelect,
    maxAllowedQuantity: maxQty,
  } = getProductAvailability(product)
  const soldOut = state === "sold_out"

  return (
    <SelectableCard
      disabled={!canSelect}
      onActivate={() => {
        if (supportsQty && quantity === 0) {
          onIncrement()
        } else {
          onSelect()
        }
      }}
      className={cn(
        "w-full flex items-center gap-3 rounded-xl border-l-4 px-3 py-3 text-left transition-all",
        isSelected
          ? "border-l-primary bg-primary/10"
          : "border-l-border bg-checkout-card-bg hover:bg-muted",
        !canSelect && "opacity-60 cursor-not-allowed hover:bg-checkout-card-bg",
      )}
    >
      {!canSelect ? (
        soldOut ? (
          <SaleStateBadge state="sold_out" />
        ) : null
      ) : supportsQty ? (
        <QuantitySelector
          value={quantity}
          max={maxQty}
          onIncrement={onIncrement}
          onDecrement={onDecrement}
          onAdd={onIncrement}
          size="sm"
          className="shrink-0"
        />
      ) : (
        <div
          className={cn(
            "w-5 h-5 rounded-full border-2 flex items-center justify-center shrink-0 transition-colors",
            isSelected
              ? "bg-primary border-primary"
              : "bg-checkout-card-bg border-muted-foreground/40",
          )}
        >
          {isSelected && <Check className="w-3 h-3 text-primary-foreground" />}
        </div>
      )}

      <div className="w-14 h-14 rounded-lg overflow-hidden bg-muted shrink-0 relative">
        {product.image_url ? (
          <Image
            src={product.image_url}
            alt={product.name}
            fill
            sizes="56px"
            className="object-cover"
            {...imageOptimization(product.image_url)}
          />
        ) : (
          <div className="w-full h-full flex items-center justify-center">
            <Home className="w-5 h-5 text-muted-foreground/50" />
          </div>
        )}
      </div>

      <div className="flex-1 min-w-0">
        <div className="flex items-start gap-1.5">
          <div className="min-w-0">
            <ExpandableDescription
              text={product.name}
              clamp={2}
              className="font-medium text-sm text-pass-title leading-tight"
            />
          </div>
          <ProductInfoNote
            note={product.info_note}
            productName={product.name}
          />
        </div>
        {pricePerDay && (
          <p className="text-xs text-pass-text">
            {formatCurrency(product.price)}/night
          </p>
        )}
      </div>

      <div className="text-right shrink-0">
        {compareTotal && compareTotal > totalPrice && (
          <p className="text-xs text-pass-text line-through">
            {formatCurrency(compareTotal)}
          </p>
        )}
        <p
          className={cn(
            "font-bold text-sm",
            isSelected ? "text-primary" : "text-pass-title",
          )}
        >
          {formatCurrency(totalPrice)}
        </p>
      </div>
    </SelectableCard>
  )
}

/* ── Product image carousel (grid + showcase only) ───────── */

// Cover + additional images for a housing product. Single-image products
// render unchanged (no chevrons, no overlay click). Multi-image products
// get in-place chevrons and tap-to-lightbox using the gallery step's
// LightboxOverlay. Tap, prev, next stop propagation so the parent card's
// select-on-tap stays scoped to the non-image regions.
function ProductImageCarousel({
  images,
  alt,
  aspectClass = "aspect-[4/3]",
  showChevrons = true,
  className,
}: {
  images: string[]
  alt: string
  aspectClass?: string
  showChevrons?: boolean
  className?: string
}) {
  const { t } = useTranslation()
  const [idx, setIdx] = useState(0)
  const [lightboxOpen, setLightboxOpen] = useState(false)
  const hasMany = images.length > 1

  const safeIdx = idx < images.length ? idx : 0

  // Adjacent slides stay mounted (transparent) so their variants are already
  // in the browser cache when the user navigates; swapping src on a single
  // <Image> keeps showing the old picture until the new one finishes
  // downloading otherwise.
  const neighborIdxs = hasMany
    ? [
        ...new Set([
          (safeIdx + 1) % images.length,
          (safeIdx - 1 + images.length) % images.length,
        ]),
      ].filter((i) => i !== safeIdx)
    : []

  const next = (e: React.MouseEvent | React.KeyboardEvent) => {
    e.stopPropagation()
    setIdx((i) => (i + 1) % images.length)
  }
  const prev = (e: React.MouseEvent | React.KeyboardEvent) => {
    e.stopPropagation()
    setIdx((i) => (i - 1 + images.length) % images.length)
  }
  const openLightbox = (e: React.MouseEvent | React.KeyboardEvent) => {
    e.stopPropagation()
    setLightboxOpen(true)
  }

  if (images.length === 0) {
    return (
      <div
        className={cn(
          "w-full bg-gradient-to-br from-muted to-muted/60 flex items-center justify-center",
          aspectClass,
          className,
        )}
      >
        <Home className="w-8 h-8 text-muted-foreground/50" />
      </div>
    )
  }

  // Single-image products keep the parent's tap-to-select UX — bubble all
  // clicks. Multi-image products take over the image tap to open lightbox.
  const imageClickProps = hasMany
    ? {
        onClick: openLightbox,
        onKeyDown: (e: React.KeyboardEvent) => {
          if (e.key === "Enter" || e.key === " ") {
            if (e.key === " ") e.preventDefault()
            openLightbox(e)
          }
        },
        role: "button" as const,
        tabIndex: 0,
        "aria-label": t("checkout.housing.carousel.enlarge_aria", {
          name: alt,
        }),
        className: cn(
          "relative w-full bg-muted overflow-hidden cursor-zoom-in",
          aspectClass,
          className,
        ),
      }
    : {
        className: cn(
          "relative w-full bg-muted overflow-hidden",
          aspectClass,
          className,
        ),
      }

  return (
    <>
      <div {...imageClickProps}>
        {neighborIdxs.map((i) => (
          <Image
            key={images[i]}
            src={images[i]}
            alt=""
            aria-hidden
            fill
            sizes="(max-width: 768px) 100vw, 672px"
            className="object-cover opacity-0 pointer-events-none"
            {...imageOptimization(images[i])}
          />
        ))}
        <Image
          src={images[safeIdx]}
          alt={alt}
          fill
          sizes="(max-width: 768px) 100vw, 672px"
          className="object-cover"
          {...imageOptimization(images[safeIdx])}
        />
        {hasMany && showChevrons && (
          <>
            <button
              type="button"
              onClick={prev}
              className="absolute left-2 top-1/2 -translate-y-1/2 w-7 h-7 rounded-full bg-black/40 backdrop-blur-sm text-white flex items-center justify-center hover:bg-black/60 transition"
              aria-label={t("checkout.housing.carousel.previous_image_aria")}
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={next}
              className="absolute right-2 top-1/2 -translate-y-1/2 w-7 h-7 rounded-full bg-black/40 backdrop-blur-sm text-white flex items-center justify-center hover:bg-black/60 transition"
              aria-label={t("checkout.housing.carousel.next_image_aria")}
            >
              <ChevronRight className="w-4 h-4" />
            </button>
            <div className="absolute bottom-2 left-1/2 -translate-x-1/2 rounded-full bg-black/40 backdrop-blur-sm text-white text-[10px] font-medium px-2 py-0.5 leading-none">
              {safeIdx + 1}/{images.length}
            </div>
          </>
        )}
        {hasMany && !showChevrons && (
          <div className="absolute bottom-1 right-1 rounded bg-black/50 backdrop-blur-sm text-white text-[10px] font-medium px-1.5 py-0.5 leading-none">
            {images.length}
          </div>
        )}
      </div>
      {lightboxOpen && (
        <LightboxOverlay
          images={images.map((url, i) => ({ id: `${url}-${i}`, url }))}
          initialIndex={safeIdx}
          onClose={() => setLightboxOpen(false)}
        />
      )}
    </>
  )
}

// Build the carousel list for a product: cover first, then additional images.
function productImages(product: ProductsPass): string[] {
  const extra = Array.isArray(product.images) ? product.images : []
  return [product.image_url, ...extra].filter(
    (u): u is string => typeof u === "string" && u.length > 0,
  )
}

/* ── Grid card (single product) ──────────────────────────── */

function GridCard({
  product,
  nights,
  pricePerDay,
  isSelected,
  quantity,
  onSelect,
  onIncrement,
  onDecrement,
  horizontal = false,
}: {
  product: ProductsPass
  nights: number
  pricePerDay: boolean
  isSelected: boolean
  quantity: number
  onSelect: () => void
  onIncrement: () => void
  onDecrement: () => void
  /**
   * Full-width horizontal layout (image left, content right) for sections
   * holding a single product, so the 2-column grid doesn't leave half a
   * row empty. Stacks vertically again on mobile.
   */
  horizontal?: boolean
}) {
  const totalPrice = pricePerDay ? product.price * nights : product.price
  const compareTotal = product.compare_price
    ? pricePerDay
      ? product.compare_price * nights
      : product.compare_price
    : null
  const supportsQty = supportsQuantitySelector(product.max_per_order)
  const {
    state,
    canSelect,
    maxAllowedQuantity: maxQty,
  } = getProductAvailability(product)
  const soldOut = state === "sold_out"

  return (
    <SelectableCard
      disabled={!canSelect}
      onActivate={() => {
        if (supportsQty && quantity === 0) {
          onIncrement()
        } else {
          onSelect()
        }
      }}
      className={cn(
        "relative flex flex-col rounded-2xl border overflow-hidden text-left transition-all bg-checkout-card-bg",
        horizontal && "sm:col-span-2 sm:flex-row",
        isSelected
          ? "border-primary ring-2 ring-primary/20"
          : "border-border hover:border-muted-foreground/30",
        !canSelect && "opacity-60 cursor-not-allowed hover:border-border",
      )}
    >
      <div className={cn("relative", horizontal && "sm:w-2/5 sm:shrink-0")}>
        <ProductImageCarousel
          images={productImages(product)}
          alt={product.name}
          aspectClass="aspect-[4/3]"
        />

        {!canSelect && soldOut && (
          <div className="absolute top-2 right-2">
            <SaleStateBadge state="sold_out" />
          </div>
        )}
      </div>

      <div className={cn("p-3", horizontal && "sm:flex-1 sm:self-center")}>
        <div className="flex items-start gap-1.5">
          <p className="font-semibold text-pass-title text-sm leading-tight">
            {product.name}
          </p>
          <ProductInfoNote
            note={product.info_note}
            productName={product.name}
            className="-mt-0.5"
          />
        </div>
        {product.description && (
          <ExpandableDescription
            text={product.description}
            clamp={2}
            className="text-xs text-pass-text mt-1"
          />
        )}
        {pricePerDay && (
          <p className="text-xs text-pass-text mt-1">
            {formatCurrency(product.price)}/night
          </p>
        )}
        <div className="flex items-center justify-between mt-2">
          {compareTotal && compareTotal > totalPrice ? (
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-pass-text line-through">
                {formatCurrency(compareTotal)}
              </span>
              <span className="font-bold text-green-600 text-sm">
                {formatCurrency(totalPrice)}
              </span>
            </div>
          ) : (
            <span
              className={cn(
                "font-bold text-sm",
                isSelected ? "text-primary" : "text-pass-title",
              )}
            >
              {formatCurrency(totalPrice)}
            </span>
          )}
          {canSelect && supportsQty ? (
            // Single add affordance: the "+" lives where "Select" used to
            // be and expands into the -/n/+ stepper once in the cart. The
            // card border/ring carries the selected state.
            <QuantitySelector
              value={quantity}
              max={maxQty}
              onIncrement={onIncrement}
              onDecrement={onDecrement}
              onAdd={onIncrement}
              size="sm"
              tone="accent"
            />
          ) : (
            <span
              className={cn(
                "text-xs px-2 py-0.5 rounded-full font-medium",
                isSelected
                  ? "bg-primary/15 text-primary"
                  : "bg-muted text-muted-foreground",
              )}
            >
              {isSelected ? "Selected" : "Select"}
            </span>
          )}
        </div>
      </div>
    </SelectableCard>
  )
}

/* ── Default section card (groups products within one card) ─ */

function DefaultSectionCard({
  section,
  products,
  nights,
  pricePerDay,
  selectedProductId,
  onProductSelect,
  getQuantity,
  onIncrement,
  onDecrement,
}: {
  section: TemplateSection
  products: ProductsPass[]
  nights: number
  pricePerDay: boolean
  selectedProductId: string | null
  onProductSelect: (id: string) => void
  getQuantity: (id: string) => number
  onIncrement: (id: string) => void
  onDecrement: (id: string) => void
}) {
  const heroImage =
    section.image_url || products.find((p) => p.image_url)?.image_url

  return (
    <div
      data-edgeos-part="checkout-card"
      className="bg-checkout-card-bg rounded-2xl shadow-sm border border-border overflow-hidden"
    >
      {section.label && (
        <div className="relative h-28 sm:h-36 bg-gradient-to-br from-muted to-muted/60">
          {heroImage ? (
            <Image
              src={heroImage}
              alt={section.label}
              fill
              sizes="(max-width: 768px) 100vw, 672px"
              className="object-cover"
              {...imageOptimization(heroImage)}
            />
          ) : (
            <div className="absolute inset-0 flex items-center justify-center">
              <Home className="w-10 h-10 text-muted-foreground/50" />
            </div>
          )}
          <div className="absolute inset-0 bg-gradient-to-t from-black/60 to-transparent" />
          <div className="absolute bottom-0 left-0 right-0 p-3 sm:p-4">
            <h3 className="font-bold text-base sm:text-lg text-white">
              {section.label}
            </h3>
          </div>
        </div>
      )}
      {section.description && (
        <div className="px-3 sm:px-4 pt-3">
          <ExpandableDescription
            text={section.description}
            clamp={2}
            className="text-xs text-muted-foreground leading-relaxed"
          />
        </div>
      )}
      <div className="p-3 sm:p-4 space-y-2">
        {products.map((product) => {
          const isSelected = selectedProductId === product.id
          const totalPrice = pricePerDay
            ? product.price * nights
            : product.price
          const compareTotal = product.compare_price
            ? pricePerDay
              ? product.compare_price * nights
              : product.compare_price
            : null
          const supportsQty = supportsQuantitySelector(product.max_per_order)
          const {
            state,
            canSelect,
            maxAllowedQuantity: maxQty,
          } = getProductAvailability(product)
          const soldOut = state === "sold_out"
          const quantity = getQuantity(product.id)

          return (
            <SelectableCard
              key={product.id}
              disabled={!canSelect}
              onActivate={() => {
                if (supportsQty && quantity === 0) {
                  onIncrement(product.id)
                } else {
                  onProductSelect(product.id)
                }
              }}
              className={cn(
                "w-full flex items-center justify-between p-3 rounded-xl border-2 transition-all text-left",
                isSelected
                  ? "border-primary bg-primary/10"
                  : "border-border bg-muted hover:border-muted-foreground/30",
                !canSelect &&
                  "opacity-60 cursor-not-allowed hover:border-border",
              )}
            >
              <div className="flex items-center gap-3 min-w-0">
                {!canSelect ? (
                  soldOut ? (
                    <SaleStateBadge state="sold_out" />
                  ) : null
                ) : supportsQty ? (
                  <QuantitySelector
                    value={quantity}
                    max={maxQty}
                    onIncrement={() => onIncrement(product.id)}
                    onDecrement={() => onDecrement(product.id)}
                    onAdd={() => onIncrement(product.id)}
                    size="sm"
                    className="shrink-0"
                  />
                ) : (
                  <div
                    className={cn(
                      "w-5 h-5 rounded-full border-2 flex items-center justify-center shrink-0",
                      isSelected
                        ? "border-primary bg-primary"
                        : "border-muted-foreground/40",
                    )}
                  >
                    {isSelected && (
                      <Check className="w-3 h-3 text-primary-foreground" />
                    )}
                  </div>
                )}
                <div className="min-w-0">
                  <div className="flex items-start gap-1.5">
                    <div className="min-w-0">
                      <ExpandableDescription
                        text={product.name}
                        clamp={2}
                        className="font-medium text-pass-title text-sm leading-tight"
                      />
                    </div>
                    <ProductInfoNote
                      note={product.info_note}
                      productName={product.name}
                    />
                  </div>
                  {pricePerDay && (
                    <p className="text-xs text-pass-text">
                      {formatCurrency(product.price)}/night
                    </p>
                  )}
                </div>
              </div>
              <div className="text-right shrink-0 ml-2">
                {compareTotal && compareTotal > totalPrice && (
                  <p className="text-xs text-pass-text line-through">
                    {formatCurrency(compareTotal)}
                  </p>
                )}
                <p
                  className={cn(
                    "font-bold text-sm",
                    isSelected ? "text-primary" : "text-pass-title",
                  )}
                >
                  {formatCurrency(totalPrice)}
                </p>
              </div>
            </SelectableCard>
          )
        })}
      </div>
    </div>
  )
}

/* ── Variant: Default (grouped card per section) ─────────── */

function HousingDefault({
  groups,
  nights,
  pricePerDay,
  selectedProductId,
  onProductSelect,
  getQuantity,
  onIncrement,
  onDecrement,
}: CardListProps) {
  return (
    <div className="space-y-5">
      {groups.map(({ section, products }) => (
        <DefaultSectionCard
          key={section.key}
          section={section}
          products={products}
          nights={nights}
          pricePerDay={pricePerDay}
          selectedProductId={selectedProductId}
          onProductSelect={onProductSelect}
          getQuantity={getQuantity}
          onIncrement={onIncrement}
          onDecrement={onDecrement}
        />
      ))}
    </div>
  )
}

/* ── Showcase section card (premium hero layout) ─────────── */

function ShowcaseSectionCard({
  section,
  products,
  nights,
  pricePerDay,
  selectedProductId,
  onProductSelect,
  getQuantity,
  onIncrement,
  onDecrement,
}: {
  section: TemplateSection
  products: ProductsPass[]
  nights: number
  pricePerDay: boolean
  selectedProductId: string | null
  onProductSelect: (id: string) => void
  getQuantity: (id: string) => number
  onIncrement: (id: string) => void
  onDecrement: (id: string) => void
}) {
  const heroImage =
    section.image_url || products.find((p) => p.image_url)?.image_url

  return (
    <div className="rounded-2xl overflow-hidden bg-checkout-card-bg shadow-md border border-border">
      {heroImage ? (
        <div className="relative h-44 sm:h-56">
          <Image
            src={heroImage}
            alt={section.label || ""}
            fill
            sizes="(max-width: 768px) 100vw, 672px"
            className="object-cover"
            {...imageOptimization(heroImage)}
          />
          <div className="absolute inset-0 bg-gradient-to-b from-black/10 via-transparent to-black/50" />
          {section.label && (
            <div className="absolute bottom-0 left-0 right-0 p-4 sm:p-5">
              <div className="flex items-center gap-2">
                <div className="w-1 h-6 rounded-full bg-white/80" />
                <h3 className="font-bold text-lg sm:text-xl text-white drop-shadow-sm">
                  {section.label}
                </h3>
              </div>
            </div>
          )}
        </div>
      ) : (
        section.label && (
          <div className="px-5 pt-5 pb-2">
            <div className="flex items-center gap-2">
              <div className="w-1 h-5 rounded-full bg-primary" />
              <h3 className="font-semibold text-base text-foreground">
                {section.label}
              </h3>
            </div>
          </div>
        )
      )}
      {section.description && (
        <div className="px-4 sm:px-5 pt-4">
          <ExpandableDescription
            text={section.description}
            clamp={2}
            className="text-sm text-muted-foreground leading-relaxed"
          />
        </div>
      )}
      <div className="p-4 sm:p-5">
        <div className="space-y-3">
          {products.map((product) => {
            const isSelected = selectedProductId === product.id
            const totalPrice = pricePerDay
              ? product.price * nights
              : product.price
            const compareTotal = product.compare_price
              ? pricePerDay
                ? product.compare_price * nights
                : product.compare_price
              : null
            const supportsQty = supportsQuantitySelector(product.max_per_order)
            const {
              state,
              canSelect,
              maxAllowedQuantity: maxQty,
            } = getProductAvailability(product)
            const soldOut = state === "sold_out"
            const quantity = getQuantity(product.id)

            return (
              <SelectableCard
                key={product.id}
                disabled={!canSelect}
                onActivate={() => {
                  if (supportsQty && quantity === 0) {
                    onIncrement(product.id)
                  } else {
                    onProductSelect(product.id)
                  }
                }}
                className={cn(
                  "w-full flex items-center gap-4 p-3.5 rounded-xl transition-all text-left",
                  isSelected
                    ? "bg-primary/10 ring-2 ring-primary"
                    : "bg-muted hover:bg-muted/80 ring-1 ring-border",
                  !canSelect && "opacity-60 cursor-not-allowed hover:bg-muted",
                )}
              >
                {productImages(product).length > 0 && (
                  <div className="w-16 h-16 rounded-lg overflow-hidden bg-muted shrink-0 relative">
                    <ProductImageCarousel
                      images={productImages(product)}
                      alt={product.name}
                      aspectClass="aspect-square"
                      showChevrons={false}
                    />
                  </div>
                )}

                <div className="flex-1 min-w-0">
                  <div className="flex items-start gap-1.5">
                    <div className="min-w-0">
                      <ExpandableDescription
                        text={product.name}
                        clamp={2}
                        className="font-semibold text-sm text-pass-title leading-tight"
                      />
                    </div>
                    <ProductInfoNote
                      note={product.info_note}
                      productName={product.name}
                    />
                  </div>
                  {product.description && (
                    <ExpandableDescription
                      text={product.description}
                      clamp={2}
                      className="text-xs text-pass-text mt-0.5"
                    />
                  )}
                  {pricePerDay && (
                    <p className="text-xs text-pass-text mt-1">
                      {formatCurrency(product.price)}/night
                    </p>
                  )}
                </div>

                <div className="text-right shrink-0">
                  {compareTotal && compareTotal > totalPrice && (
                    <p className="text-xs text-pass-text line-through">
                      {formatCurrency(compareTotal)}
                    </p>
                  )}
                  <p
                    className={cn(
                      "font-bold text-base",
                      isSelected ? "text-primary" : "text-pass-title",
                    )}
                  >
                    {formatCurrency(totalPrice)}
                  </p>
                </div>

                {!canSelect ? (
                  soldOut ? (
                    <SaleStateBadge state="sold_out" />
                  ) : null
                ) : supportsQty ? (
                  <QuantitySelector
                    value={quantity}
                    max={maxQty}
                    onIncrement={() => onIncrement(product.id)}
                    onDecrement={() => onDecrement(product.id)}
                    onAdd={() => onIncrement(product.id)}
                    size="sm"
                    className="shrink-0"
                  />
                ) : (
                  <div
                    className={cn(
                      "w-5 h-5 rounded-full border-2 flex items-center justify-center shrink-0",
                      isSelected
                        ? "border-primary bg-primary"
                        : "border-muted-foreground/40 bg-checkout-card-bg",
                    )}
                  >
                    {isSelected && (
                      <Check className="w-3 h-3 text-primary-foreground" />
                    )}
                  </div>
                )}
              </SelectableCard>
            )
          })}
        </div>
      </div>
    </div>
  )
}

/* ── Variant: Showcase (premium hero sections) ───────────── */

function HousingShowcase({
  groups,
  nights,
  pricePerDay,
  selectedProductId,
  onProductSelect,
  getQuantity,
  onIncrement,
  onDecrement,
}: CardListProps) {
  return (
    <div className="space-y-6">
      {groups.map(({ section, products }) => (
        <ShowcaseSectionCard
          key={section.key}
          section={section}
          products={products}
          nights={nights}
          pricePerDay={pricePerDay}
          selectedProductId={selectedProductId}
          onProductSelect={onProductSelect}
          getQuantity={getQuantity}
          onIncrement={onIncrement}
          onDecrement={onDecrement}
        />
      ))}
    </div>
  )
}

/* ── Variant: Compact (minimal horizontal rows) ───────────── */

function HousingCompact({
  groups,
  nights,
  pricePerDay,
  selectedProductId,
  onProductSelect,
  getQuantity,
  onIncrement,
  onDecrement,
}: CardListProps) {
  return (
    <div className="space-y-4">
      {groups.map(({ section, products }) => (
        <div key={section.key} className="space-y-2">
          {(section.label || section.image_url || section.description) && (
            <SectionHeader section={section} />
          )}
          {products.map((product) => (
            <CompactCard
              key={product.id}
              product={product}
              nights={nights}
              pricePerDay={pricePerDay}
              isSelected={selectedProductId === product.id}
              quantity={getQuantity(product.id)}
              onSelect={() => onProductSelect(product.id)}
              onIncrement={() => onIncrement(product.id)}
              onDecrement={() => onDecrement(product.id)}
            />
          ))}
        </div>
      ))}
    </div>
  )
}

/* ── Variant: Grid (2-column gallery cards) ───────────────── */

function HousingGrid({
  groups,
  nights,
  pricePerDay,
  selectedProductId,
  onProductSelect,
  getQuantity,
  onIncrement,
  onDecrement,
}: CardListProps) {
  return (
    <div className="space-y-6">
      {groups.map(({ section, products }) => (
        <div key={section.key} className="space-y-3">
          {(section.label || section.image_url || section.description) && (
            <SectionHeader section={section} />
          )}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {products.map((product) => (
              <GridCard
                key={product.id}
                product={product}
                nights={nights}
                pricePerDay={pricePerDay}
                isSelected={selectedProductId === product.id}
                quantity={getQuantity(product.id)}
                onSelect={() => onProductSelect(product.id)}
                onIncrement={() => onIncrement(product.id)}
                onDecrement={() => onDecrement(product.id)}
                horizontal={products.length === 1}
              />
            ))}
          </div>
        </div>
      ))}
    </div>
  )
}

/* ── Main export ──────────────────────────────────────────── */

export default function VariantHousingDate({
  products,
  onSkip,
  templateConfig,
}: VariantProps) {
  const { cart, selectHousing, updateHousingQuantity, clearHousing } =
    useCheckout()
  const { getCity } = useCityProvider()
  const city = getCity()

  const popupStart = useMemo(() => {
    if (city?.start_date) return parseDate(city.start_date)
    return new Date(Date.now() + 7 * 24 * 60 * 60 * 1000)
  }, [city?.start_date])

  const popupEnd = useMemo(() => {
    if (city?.end_date) return parseDate(city.end_date)
    return new Date(Date.now() + 14 * 24 * 60 * 60 * 1000)
  }, [city?.end_date])

  const [checkIn, setCheckIn] = useState<Date>(
    cart.housing?.checkIn ? new Date(cart.housing.checkIn) : popupStart,
  )
  const [checkOut, setCheckOut] = useState<Date>(
    cart.housing?.checkOut ? new Date(cart.housing.checkOut) : popupEnd,
  )
  const [selectedProductId, setSelectedProductId] = useState<string | null>(
    cart.housing?.productId || null,
  )

  const nights = calculateNights(
    formatDateInput(checkIn),
    formatDateInput(checkOut),
  )

  // Sync local selection when housing is cleared externally (e.g. cart drawer X)
  const prevHousingRef = useRef(cart.housing)
  useEffect(() => {
    const wasSet = prevHousingRef.current != null
    prevHousingRef.current = cart.housing
    // Only clear when housing transitions from set → null (external clear)
    if (wasSet && !cart.housing && selectedProductId) {
      setSelectedProductId(null)
    }
  }, [cart.housing, selectedProductId])

  useEffect(() => {
    if (selectedProductId) {
      selectHousing(
        selectedProductId,
        formatDateInput(checkIn),
        formatDateInput(checkOut),
      )
    }
  }, [selectedProductId, checkIn, checkOut, selectHousing])

  const handleProductSelect = (productId: string) => {
    if (selectedProductId === productId) {
      setSelectedProductId(null)
      clearHousing()
    } else {
      setSelectedProductId(productId)
    }
  }

  const getQuantity = (productId: string) => {
    if (
      selectedProductId === productId &&
      cart.housing?.productId === productId
    ) {
      return cart.housing.quantity
    }
    // Product just selected locally, housing effect hasn't run yet — show 1
    if (selectedProductId === productId) {
      return 1
    }
    return 0
  }

  const handleIncrement = (productId: string) => {
    if (
      selectedProductId === productId &&
      cart.housing?.productId === productId
    ) {
      updateHousingQuantity(cart.housing.quantity + 1)
    } else if (selectedProductId !== productId) {
      setSelectedProductId(productId)
    }
  }

  const handleDecrement = (productId: string) => {
    if (
      selectedProductId === productId &&
      cart.housing?.productId === productId
    ) {
      const next = cart.housing.quantity - 1
      if (next <= 0) {
        setSelectedProductId(null)
        clearHousing()
      } else {
        updateHousingQuantity(next)
      }
    }
  }

  const handleSkip = () => {
    setSelectedProductId(null)
    clearHousing()
    onSkip?.()
  }

  const sections = useMemo(
    () => parseSections(templateConfig),
    [templateConfig],
  )
  const groups = useMemo(
    () => buildHousingSectionGroups(products, sections),
    [products, sections],
  )

  const totalProducts = groups.reduce((n, g) => n + g.products.length, 0)

  if (totalProducts === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-12 text-center">
        <Home className="w-12 h-12 text-muted-foreground/50 mb-4" />
        <h3 className="text-lg font-semibold text-foreground mb-2">
          No Housing Available
        </h3>
        <p className="text-muted-foreground max-w-md mb-6">
          Housing options are not currently available for this event. You can
          continue to the next step.
        </p>
        <Button variant="outline" onClick={handleSkip}>
          Continue without housing
        </Button>
      </div>
    )
  }

  const variant = (templateConfig?.variant as string) || "default"
  const showDates = templateConfig?.show_dates !== false
  // When dates are hidden, per-night pricing becomes meaningless — collapse
  // the totals to flat product.price so all card components render consistently.
  const pricePerDay = showDates && templateConfig?.price_per_day !== false

  const cardProps: CardListProps = {
    groups,
    nights,
    pricePerDay,
    selectedProductId,
    onProductSelect: handleProductSelect,
    getQuantity,
    onIncrement: handleIncrement,
    onDecrement: handleDecrement,
    onSkip: handleSkip,
  }

  const VARIANT_MAP: Record<string, typeof HousingDefault> = {
    default: HousingDefault,
    compact: HousingCompact,
    grid: HousingGrid,
    showcase: HousingShowcase,
  }
  const VariantLayout = VARIANT_MAP[variant] ?? HousingDefault

  return (
    <div className="space-y-6">
      {showDates && (
        <DatePickerSection
          checkIn={checkIn}
          checkOut={checkOut}
          popupStart={popupStart}
          popupEnd={popupEnd}
          nights={nights}
          pricePerDay={pricePerDay}
          onCheckInChange={setCheckIn}
          onCheckOutChange={setCheckOut}
        />
      )}
      <VariantLayout {...cardProps} />
    </div>
  )
}
