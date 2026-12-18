"use client"

import { useQuery } from "@tanstack/react-query"
import { useRouter } from "next/navigation"
import { useCallback } from "react"
import { currentHumanQueryOptions } from "@/hooks/currentHumanQuery"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { endSession } from "@/lib/session"

const useAuth = () => {
  const router = useRouter()
  const isAuthenticated = useIsAuthenticated()

  const {
    data: user = null,
    isLoading: isUserLoading,
    isError,
  } = useQuery({
    ...currentHumanQueryOptions(),
    enabled: isAuthenticated,
  })

  const logout = useCallback(() => {
    // The query provider swaps to a fresh cache for the signed-out session.
    endSession()
    router.push("/auth")
  }, [router])

  return {
    user,
    isUserLoading,
    isLoggedIn: !!user || isUserLoading,
    isError,
    logout,
  }
}

export default useAuth
