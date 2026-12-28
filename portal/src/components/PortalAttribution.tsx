"use client"

import { usePathname, useSearchParams } from "next/navigation"
import { useEffect } from "react"
import { captureAttribution } from "@/lib/attribution"

export function PortalAttribution() {
  const pathname = usePathname()
  const params = useSearchParams()

  useEffect(() => {
    // OpenCheckoutRuntime handles checkout routes and excludes previews.
    if (!pathname.startsWith("/checkout/")) captureAttribution(params)
  }, [pathname, params])

  return null
}
