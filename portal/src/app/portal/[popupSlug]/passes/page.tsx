"use client"

import PortalPassesProvider from "@/components/providers/PortalPassesProvider"
import HomePasses from "./HomePasses"

export default function PassesPage() {
  return (
    <PortalPassesProvider>
      <HomePasses />
    </PortalPassesProvider>
  )
}
