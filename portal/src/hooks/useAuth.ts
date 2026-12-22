"use client"

import { useQuery } from "@tanstack/react-query"
import { useCallback } from "react"
import { HumansService } from "@/client"
import { useIsAuthenticated } from "@/hooks/useIsAuthenticated"
import { clearAuthToken } from "@/lib/auth-session"
import { queryKeys } from "@/lib/query-keys"

const useAuth = () => {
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
    // A full page load, so nothing in flight for this person can write to
    // the next one's cache.
    clearAuthToken({ assign: "/auth" })
  }, [])

  return {
    user,
    isUserLoading,
    isLoggedIn: !!user || isUserLoading,
    isError,
    logout,
  }
}

export default useAuth
