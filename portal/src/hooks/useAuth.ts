"use client"

import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useRouter } from "next/navigation"
import { useCallback } from "react"
import { currentHumanQueryOptions } from "@/hooks/currentHumanQuery"
import {
  dispatchAuthChange,
  useIsAuthenticated,
} from "@/hooks/useIsAuthenticated"

const useAuth = () => {
  const router = useRouter()
  const queryClient = useQueryClient()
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
    localStorage.removeItem("token")
    dispatchAuthChange()
    queryClient.clear()

    router.push("/auth")
  }, [queryClient, router])

  return {
    user,
    isUserLoading,
    isLoggedIn: !!user || isUserLoading,
    isError,
    logout,
  }
}

export default useAuth
