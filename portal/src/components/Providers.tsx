"use client"

import "@/i18n/config"
import type { ReactNode } from "react"
import HelpButton from "@/components/HelpButton"
import { SidebarProvider } from "@/components/Sidebar/SidebarComponents"
import { TooltipProvider } from "@/components/ui/tooltip"
import ApplicationProvider from "@/providers/applicationProvider"
import CityProvider from "@/providers/cityProvider"
import DiscountProvider from "@/providers/discountProvider"
import { LanguageProvider } from "@/providers/languageProvider"
import ThemeProvider, { useResolvedTheme } from "@/providers/themeProvider"

/**
 * The `icon_rail` and `top_nav` portal shells keep the desktop sidebar
 * collapsed (a rail of icons, or hidden behind the top bar). The mobile sheet
 * is unaffected: it has its own open state.
 */
const ThemedSidebarProvider = ({ children }: { children: ReactNode }) => {
  const shell = useResolvedTheme().layout?.portal_shell
  if (shell === "icon_rail" || shell === "top_nav") {
    return (
      <SidebarProvider open={false} onOpenChange={() => {}}>
        {children}
      </SidebarProvider>
    )
  }
  return <SidebarProvider>{children}</SidebarProvider>
}

const Providers = ({ children }: { children: ReactNode }) => {
  return (
    <CityProvider>
      <ThemeProvider>
        <LanguageProvider>
          <TooltipProvider>
            <ApplicationProvider>
              <DiscountProvider>
                {/* Passes state is not provided here: only the Passes page and
                    the purchase flows read it, and they mount their own
                    (see PortalPassesProvider), so other pages do not load
                    attendees, purchases and products. */}
                <ThemedSidebarProvider>
                  {children}
                  <HelpButton />
                </ThemedSidebarProvider>
              </DiscountProvider>
            </ApplicationProvider>
          </TooltipProvider>
        </LanguageProvider>
      </ThemeProvider>
    </CityProvider>
  )
}
export default Providers
