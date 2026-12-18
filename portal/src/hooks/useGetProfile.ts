"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { HumanProfileUpdate } from "@/client"
import { type HumanSelfPublic, HumansService } from "@/client"
import { currentHumanQueryOptions } from "@/hooks/currentHumanQuery"
import { queryKeys } from "@/lib/query-keys"

export type UpdateProfilePayload = Partial<
  Pick<
    HumanProfileUpdate,
    | "first_name"
    | "last_name"
    | "telegram"
    | "gender"
    | "age"
    | "residence"
    | "picture_url"
  >
>

interface UseGetProfileReturn {
  profile: HumanSelfPublic | null
  isLoading: boolean
  error: string | null
  refresh: () => Promise<void>
  isUpdating: boolean
  updateError: string | null
  updateProfile: (
    payload: UpdateProfilePayload,
  ) => Promise<HumanSelfPublic | null>
}

const useGetProfile = (): UseGetProfileReturn => {
  const queryClient = useQueryClient()

  const {
    data: profile = null,
    isLoading,
    error: queryError,
    refetch,
  } = useQuery(currentHumanQueryOptions())

  const updateMutation = useMutation({
    mutationFn: async (payload: UpdateProfilePayload) => {
      return HumansService.updateCurrentHuman({
        requestBody: payload as HumanProfileUpdate,
      })
    },
    onSuccess: (updated) => {
      queryClient.setQueryData(
        queryKeys.profile.current,
        (old: HumanSelfPublic | null) =>
          old ? { ...old, ...updated } : updated,
      )
      // Applications embed the person (`application.human`), and the
      // application form and checkout prefill from it: refresh them (the
      // checkout's own lookup lives under the same key prefix), so a draft
      // opened next never brings back the old values.
      void queryClient.invalidateQueries({
        queryKey: queryKeys.applications.mine(),
      })
    },
  })

  const updateProfile = async (
    payload: UpdateProfilePayload,
  ): Promise<HumanSelfPublic | null> => {
    try {
      return await updateMutation.mutateAsync(payload)
    } catch {
      return null
    }
  }

  return {
    profile,
    isLoading,
    error: queryError?.message ?? null,
    refresh: async () => {
      await refetch()
    },
    isUpdating: updateMutation.isPending,
    updateError: updateMutation.error?.message ?? null,
    updateProfile,
  }
}

export default useGetProfile
