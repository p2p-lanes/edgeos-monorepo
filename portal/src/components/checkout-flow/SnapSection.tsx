"use client"

import { useEffect, useRef, useState } from "react"

type Gsap = typeof import("gsap").default

// gsap only animates sections the buyer scrolls back into, so it is fetched
// after the checkout renders instead of shipping in the checkout's first
// bundle. Shared by every section; the first one to mount starts the fetch.
let loadedGsap: Gsap | null = null
let gsapRequest: Promise<Gsap> | null = null
function loadGsap(): Promise<Gsap> {
  gsapRequest ??= import("gsap").then((module) => {
    loadedGsap = module.default
    return loadedGsap
  })
  gsapRequest.catch(() => {
    gsapRequest = null
  })
  return gsapRequest
}

// The hidden start state of the entrance animation, as plain inline styles
// (what gsap.set would write), so a section can hide before gsap arrives.
const HIDDEN_WATERMARK = {
  opacity: "0",
  transform: "translate(0px, 60px)",
  filter: "blur(8px)",
}
const HIDDEN_TITLE = {
  opacity: "0",
  transform: "translate(-32px, 0px)",
  filter: "",
}
const HIDDEN_SUBTITLE = {
  opacity: "0",
  transform: "translate(0px, 8px)",
  filter: "",
}

function applyStyles(
  elements: (HTMLElement | null)[],
  styles: { opacity: string; transform: string; filter: string },
) {
  for (const el of elements) {
    if (!el) continue
    el.style.opacity = styles.opacity
    el.style.transform = styles.transform
    el.style.filter = styles.filter
  }
}

export default function SnapSection({
  id,
  children,
  bottomPadding = "8rem",
  // Most steps read as a centred column; card-grid steps pass a wider class so
  // their cards have room to sit side by side. Both literals live here and at
  // the call site so Tailwind keeps them.
  widthClass = "max-w-2xl",
}: {
  id: string
  children: React.ReactNode
  bottomPadding?: string
  widthClass?: string
}) {
  const ref = useRef<HTMLElement>(null)
  // null until the IntersectionObserver reports for the first time. The
  // distinction matters: a section that is ALREADY on screen at that first
  // report (the above-the-fold one) must keep its server-rendered, fully
  // visible state — hiding it to replay the entrance animation makes the
  // title flash: paint → hide → animate back in. Entrance animations are
  // only for sections the user scrolls INTO.
  const [visible, setVisible] = useState<boolean | null>(null)
  const hasBeenHiddenRef = useRef(false)

  useEffect(() => {
    const el = ref.current
    if (!el) return
    const observer = new IntersectionObserver(
      ([entry]) => setVisible(entry.isIntersecting),
      { rootMargin: "-35% 0px -55% 0px", threshold: 0 },
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    loadGsap().catch(() => {
      // Animations are decoration: without gsap sections simply stay visible.
    })
  }, [])

  useEffect(() => {
    if (visible === null) return
    const el = ref.current
    if (!el) return
    let cancelled = false

    const watermarkChars = Array.from(
      el.querySelectorAll<HTMLElement>("[data-watermark-char]"),
    )
    const titleEl = el.querySelector<HTMLElement>("[data-section-title]")
    const subtitleEl = el.querySelector<HTMLElement>("[data-section-subtitle]")

    const animateIn = (gsap: Gsap) => {
      if (watermarkChars.length > 0) {
        gsap.fromTo(
          watermarkChars,
          { opacity: 0, y: 60, filter: "blur(8px)" },
          {
            opacity: 1,
            y: 0,
            filter: "blur(0px)",
            duration: 0.7,
            ease: "power3.out",
            stagger: { each: 0.04, from: "start" },
          },
        )
      }
      if (titleEl) {
        gsap.fromTo(
          titleEl,
          { opacity: 0, x: -32 },
          { opacity: 1, x: 0, duration: 0.55, ease: "power2.out", delay: 0.1 },
        )
      }
      if (subtitleEl) {
        gsap.fromTo(
          subtitleEl,
          { opacity: 0, y: 8 },
          { opacity: 1, y: 0, duration: 0.45, ease: "power1.out", delay: 0.3 },
        )
      }
    }

    if (visible && hasBeenHiddenRef.current) {
      if (loadedGsap) {
        animateIn(loadedGsap)
      } else {
        loadGsap()
          .then((gsap) => {
            if (!cancelled) animateIn(gsap)
          })
          .catch(() => {
            // No gsap: show the section without the entrance animation.
            if (cancelled) return
            applyStyles([...watermarkChars, titleEl, subtitleEl], {
              opacity: "",
              transform: "",
              filter: "",
            })
          })
      }
    } else if (!visible) {
      hasBeenHiddenRef.current = true
      if (loadedGsap) {
        if (watermarkChars.length > 0) {
          loadedGsap.set(watermarkChars, {
            opacity: 0,
            y: 60,
            filter: "blur(8px)",
          })
        }
        if (titleEl) loadedGsap.set(titleEl, { opacity: 0, x: -32 })
        if (subtitleEl) loadedGsap.set(subtitleEl, { opacity: 0, y: 8 })
      } else {
        applyStyles(watermarkChars, HIDDEN_WATERMARK)
        applyStyles([titleEl], HIDDEN_TITLE)
        applyStyles([subtitleEl], HIDDEN_SUBTITLE)
      }
    }

    return () => {
      cancelled = true
      loadedGsap?.killTweensOf(
        [...watermarkChars, titleEl, subtitleEl].filter(Boolean),
      )
    }
  }, [visible])

  // Single-axis scroll model. Every section is at least one viewport tall
  // (`--snap-section-h` = the scroll container's clientHeight) and content
  // taller than that simply extends the section — it scrolls on the MAIN
  // axis like any web page. Combined with `scroll-snap-type: y mandatory`
  // on the container this gives crisp per-section snapping for short
  // sections while tall ones stay freely scrollable (a snap area larger
  // than the snapport is a valid rest position anywhere it covers it, per
  // the scroll-snap spec). No nested scrollers, no snap juggling.
  return (
    <section
      id={id}
      ref={ref}
      className={`flex flex-col justify-start px-4 ${widthClass} mx-auto`}
      style={{
        minHeight: "var(--snap-section-h, 100vh)",
        paddingTop: "calc(var(--snap-nav-h, 48px) + 4rem)",
        paddingBottom: bottomPadding,
      }}
    >
      {children}
    </section>
  )
}
