"use client"

import {
  type CSSProperties,
  Fragment,
  useLayoutEffect,
  useRef,
  useState,
} from "react"
import { cn } from "@/lib/utils"
import type { WatermarkStyle } from "./ScrollySectionNav"

export default function SectionHeader({
  title,
  subtitle,
  variant,
  watermark,
  watermarkStyle = "none",
  showTitle = true,
  showWatermark = true,
}: {
  title: string
  subtitle?: string
  variant?: string
  watermark?: string
  watermarkStyle?: WatermarkStyle
  showTitle?: boolean
  showWatermark?: boolean
}) {
  if (variant === "snap") {
    return (
      <SnapSectionHeader
        title={title}
        subtitle={subtitle}
        watermark={watermark}
        watermarkStyle={watermarkStyle}
        showTitle={showTitle}
        showWatermark={showWatermark}
      />
    )
  }

  return (
    // `checkout-step` is the legacy combined hook, kept on the outer block so
    // existing Custom CSS still matches; `checkout-step-header` is the
    // specific heading container.
    <div data-edgeos-part="checkout-step" className="mb-4">
      <div data-edgeos-part="checkout-step-header">
        {showTitle && (
          <h2 className="text-xl font-bold tracking-tight text-checkout-title">
            {title}
          </h2>
        )}
        {subtitle && (
          <p className="text-sm text-checkout-subtitle mt-0.5">{subtitle}</p>
        )}
      </div>
    </div>
  )
}

function SnapSectionHeader({
  title,
  subtitle,
  watermark,
  watermarkStyle,
  showTitle,
  showWatermark,
}: {
  title: string
  subtitle?: string
  watermark?: string
  watermarkStyle: WatermarkStyle
  showTitle: boolean
  showWatermark: boolean
}) {
  // An empty watermark repeats the title, so the two never disagree.
  const watermarkText = watermark?.trim() || title
  // All variants use the themed checkout_watermark_color. The user-configured
  // alpha controls the watermark's visual weight; the `style` variants live on
  // for future tweaks (e.g. stroke) but no longer hardcode gray/white.
  const watermarkClassName = cn(
    "absolute sm:-top-8 left-0 sm:text-[7rem] -top-4 text-[5rem] font-black leading-none select-none pointer-events-none whitespace-nowrap z-[5] text-checkout-watermark",
  )
  const watermarkInlineStyle =
    watermarkStyle === "stroke"
      ? { WebkitTextStroke: "1px currentColor" }
      : undefined

  const wrapperRef = useRef<HTMLDivElement>(null)
  const watermarkRef = useRef<HTMLParagraphElement>(null)
  const titleRef = useRef<HTMLHeadingElement>(null)
  const [watermarkScale, setWatermarkScale] = useState(1)
  // Mirrors the title's casing (theme, preset or Custom CSS may uppercase it)
  // so the echo reads as the same word.
  const [titleTextTransform, setTitleTextTransform] = useState<
    CSSProperties["textTransform"] | undefined
  >(undefined)

  useLayoutEffect(() => {
    const fit = () => {
      const heading = titleRef.current
      if (heading) {
        const transform = getComputedStyle(heading).textTransform
        setTitleTextTransform(
          transform && transform !== "none"
            ? (transform as CSSProperties["textTransform"])
            : undefined,
        )
      }
      const p = watermarkRef.current
      const wrap = wrapperRef.current
      if (!p || !wrap || watermarkText.length === 0) return
      const prevTransform = p.style.transform
      p.style.transform = "none"
      const natural = p.getBoundingClientRect().width
      const available = wrap.getBoundingClientRect().width
      p.style.transform = prevTransform
      setWatermarkScale(
        natural > 0 && natural > available ? available / natural : 1,
      )
    }
    fit()
    const ro = new ResizeObserver(fit)
    if (wrapperRef.current) ro.observe(wrapperRef.current)
    if (watermarkRef.current) ro.observe(watermarkRef.current)
    // Restyling the title (e.g. Custom CSS uppercasing it) changes its size.
    if (titleRef.current) ro.observe(titleRef.current)
    const fonts = (document as Document & { fonts?: FontFaceSet }).fonts
    if (fonts?.ready) fonts.ready.then(fit).catch(() => {})
    return () => ro.disconnect()
  }, [watermarkText])

  return (
    <>
      <div
        data-edgeos-part="checkout-step"
        className={cn(showWatermark ? "mb-8" : "mb-2")}
      >
        <div
          ref={wrapperRef}
          data-edgeos-part="checkout-step-header"
          className={cn(
            "relative",
            showWatermark && "min-h-[2rem] sm:min-h-[3rem]",
          )}
        >
          {showWatermark && (
            <p
              ref={watermarkRef}
              aria-hidden="true"
              data-edgeos-part="checkout-watermark"
              className={watermarkClassName}
              style={{
                ...watermarkInlineStyle,
                textTransform: titleTextTransform,
                transform: `scale(${watermarkScale})`,
                transformOrigin: "top left",
              }}
            >
              {watermarkText.split("").map((char, i) => (
                <span
                  key={i}
                  data-watermark-char
                  style={{ display: "inline-block" }}
                >
                  {char === " " ? "\u00A0" : char}
                </span>
              ))}
            </p>
          )}
          {showTitle && (
            <h2
              ref={titleRef}
              data-section-title
              aria-label={title}
              className="relative text-2xl sm:text-4xl font-bold tracking-tight text-checkout-title z-10 drop-shadow-[0_0_12px_rgba(255,255,255,0.9)]"
            >
              {/* One inline-block per letter keeps icon fonts from forming
                  ligatures. Letters are grouped per word so a long title
                  wraps between words, never inside one. */}
              {title.split(" ").map((word, w) => (
                <Fragment key={w}>
                  {w > 0 && " "}
                  <span className="whitespace-nowrap">
                    {word.split("").map((char, i) => (
                      <span
                        key={i}
                        data-title-char
                        style={{ display: "inline-block" }}
                      >
                        {char}
                      </span>
                    ))}
                  </span>
                </Fragment>
              ))}
            </h2>
          )}
        </div>
      </div>
      {subtitle && (
        <p
          data-section-subtitle
          className="text-base sm:text-lg text-checkout-subtitle my-2 rounded px-1 w-fit"
        >
          {subtitle}
        </p>
      )}
    </>
  )
}
