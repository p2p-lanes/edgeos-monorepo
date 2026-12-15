import { Amarante, Oswald, Quicksand } from "next/font/google"

// `preload: false` on all three: this module is part of every checkout's
// bundle (StepperCheckoutFlow imports it), so preloading made every checkout
// download the Amanita faces whatever its skin. Without the preload a face is
// fetched only when text inside the `.checkout-amanita` wrapper uses it, i.e.
// only on checkouts that run the Amanita skin.

export const amaranteFont = Amarante({
  weight: "400",
  subsets: ["latin"],
  variable: "--font-amanita-display",
  display: "swap",
  preload: false,
})
export const oswaldFont = Oswald({
  subsets: ["latin"],
  variable: "--font-amanita-condensed",
  display: "swap",
  preload: false,
})
export const quicksandFont = Quicksand({
  subsets: ["latin"],
  variable: "--font-amanita-sans",
  display: "swap",
  preload: false,
})

/** Combined className to place on the `.checkout-amanita` wrapper so the three
 *  font CSS variables are in scope for the skin CSS. */
export const amanitaFontVars = `${amaranteFont.variable} ${oswaldFont.variable} ${quicksandFont.variable}`
