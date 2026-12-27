"use client"

import {
  hasVisibleSurfaceBackground,
  type SurfaceBackground,
} from "@edgeos/shared-theme"
import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect } from "react"
import AuthForm from "@/app/auth/AuthForm"
import Quote from "@/app/auth/Quote"
import { ThemeBackgroundLayer } from "@/components/ThemeBackgroundLayer"
import { Loader } from "@/components/ui/Loader"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { getSafeReturnTo } from "@/lib/safe-return-to"
import { useTenant } from "@/providers/tenantProvider"
import { useResolvedTheme } from "@/providers/themeProvider"

function AuthContent() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const loggedIn = useIsAuthenticated()
  const theme = useResolvedTheme()
  const { tenant } = useTenant()
  const loginLayout = theme.layout?.login_layout ?? "split"
  const loginBackground = theme.backgrounds?.login

  useEffect(() => {
    if (loggedIn) {
      router.replace(getSafeReturnTo(searchParams.get("redirect")) ?? "/portal")
    }
  }, [loggedIn, router, searchParams])

  if (loggedIn) {
    return (
      <div className="w-full h-full">
        <Loader fullScreen />
      </div>
    )
  }

  if (loginLayout === "centered") {
    // Full-bleed backdrop: the theme's login background, or the tenant's
    // cover image under a light scrim so the card stays the focus.
    const backdrop: SurfaceBackground | undefined = hasVisibleSurfaceBackground(
      loginBackground,
    )
      ? loginBackground
      : tenant?.image_url
        ? {
            type: "media",
            media_type: "image",
            media_url: tenant.image_url,
            overlay_color: "#000000",
            overlay_opacity: 25,
          }
        : undefined
    return (
      <div
        data-login-layout="centered"
        data-edgeos-part="login-page"
        className="relative flex min-h-screen items-center justify-center overflow-hidden bg-muted px-4 py-10"
      >
        <ThemeBackgroundLayer background={backdrop} />
        <div
          data-edgeos-part="login-card"
          className="portal-theme-card relative w-full max-w-md rounded-[calc(var(--radius)+0.5rem)] border bg-card text-card-foreground shadow-xl"
        >
          <AuthForm layout="centered" />
        </div>
      </div>
    )
  }

  if (loginLayout === "minimal") {
    return (
      <div
        data-login-layout="minimal"
        data-edgeos-part="login-page"
        className="relative flex min-h-screen items-center justify-center overflow-hidden bg-background px-4"
      >
        <ThemeBackgroundLayer background={loginBackground} />
        <AuthForm layout="minimal" />
      </div>
    )
  }

  return (
    <div
      data-login-layout="split"
      data-edgeos-part="login-page"
      className="flex min-h-screen"
    >
      <Quote background={loginBackground} />
      <AuthForm />
    </div>
  )
}

export default function AuthPage() {
  return (
    <Suspense
      fallback={
        <div className="w-full h-full">
          <Loader fullScreen />
        </div>
      }
    >
      <AuthContent />
    </Suspense>
  )
}
