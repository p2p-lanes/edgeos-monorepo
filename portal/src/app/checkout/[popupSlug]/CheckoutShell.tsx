"use client"

import type { ReactNode } from "react"
import type { PopupPublic } from "@/client"
import { CheckoutBackgroundImage } from "@/components/CheckoutBackgroundImage"
import { CheckoutBackgroundVideo } from "@/components/CheckoutBackgroundVideo"
import { SidebarProvider } from "@/components/Sidebar/SidebarComponents"
import { ThemeBackgroundLayer } from "@/components/ThemeBackgroundLayer"
import { getCheckoutBackground } from "@/lib/background-image"
import { useResolvedTheme } from "@/providers/themeProvider"

/** Page chrome around the checkout: the popup's configured background and the
 *  collapsed sidebar the flow renders inside. Shared by the buyer-facing page
 *  and the backoffice preview so both sit on the same canvas.
 *
 *  `--checkout-chrome-top` is the height of any host chrome stacked above the
 *  checkout (the Portal's mobile sidebar bar). It is unset everywhere else, so
 *  the scroller stays a full viewport tall instead of overflowing its host. */
export function CheckoutShell({
  popup,
  children,
}: {
  popup: PopupPublic
  children: ReactNode
}) {
  const background = getCheckoutBackground(popup, "checkout")
  // The theme's checkout surface (`backgrounds.checkout`) sits under the
  // popup's own checkout media, so an explicit popup image still wins.
  const themeBackground = useResolvedTheme().backgrounds?.checkout

  return (
    <SidebarProvider
      defaultOpen={false}
      className="block min-h-0"
      style={
        {
          "--sidebar-width": "0px",
          "--sidebar-width-icon": "0px",
        } as React.CSSProperties
      }
    >
      <main
        data-edgeos-part="checkout-page"
        className="relative isolate h-[calc(100svh_-_var(--checkout-chrome-top,0px))] overflow-y-auto bg-background no-scrollbar"
      >
        <div className="relative min-h-full">
          <ThemeBackgroundLayer
            background={themeBackground}
            className="sticky inset-auto top-0 -z-10 -mb-[calc(100svh_-_var(--checkout-chrome-top,0px))] h-[calc(100svh_-_var(--checkout-chrome-top,0px))] w-full"
          />
          {background.type === "image" && (
            <CheckoutBackgroundImage url={background.url} position="absolute" />
          )}
          {background.type === "video" && (
            <CheckoutBackgroundVideo url={background.url} position="absolute" />
          )}
          {children}
        </div>
      </main>
    </SidebarProvider>
  )
}
