"use client"

import { useRouter, useSearchParams } from "next/navigation"
import { Suspense, useEffect } from "react"
import AuthForm from "@/app/auth/AuthForm"
import Quote from "@/app/auth/Quote"
import { Loader } from "@/components/ui/Loader"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { getSafeReturnTo } from "@/lib/safe-return-to"

function AuthContent() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const loggedIn = useIsAuthenticated()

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

  return (
    <div className="flex min-h-screen">
      <Quote />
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
