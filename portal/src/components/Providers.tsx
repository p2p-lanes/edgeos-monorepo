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
import ThemeProvider from "@/providers/themeProvider"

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
                <SidebarProvider>
                  {children}
                  <HelpButton />
                </SidebarProvider>
              </DiscountProvider>
            </ApplicationProvider>
          </TooltipProvider>
        </LanguageProvider>
      </ThemeProvider>
    </CityProvider>
  )
}
export default Providers
