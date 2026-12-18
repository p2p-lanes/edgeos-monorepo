"use client"

import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useRouter } from "next/navigation"
import { useCallback } from "react"
import { HumansService } from "@/client"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { clearAuthToken } from "@/lib/auth-session"
import { queryKeys } from "@/lib/query-keys"

const useAuth = () => {
  const router = useRouter()
  const queryClient = useQueryClient()
  const isAuthenticated = useIsAuthenticated()

  const {
    data: user = null,
    isLoading: isUserLoading,
    isError,
  } = useQuery({
    queryKey: queryKeys.profile.current,
    queryFn: async () => HumansService.getCurrentHumanInfo(),
    enabled: isAuthenticated,
  })

  const logout = useCallback(() => {
    clearAuthToken("notify")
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
