import { queryOptions } from "@tanstack/react-query"
import { HumansService } from "@/client"
import { queryKeys } from "@/lib/query-keys"
import { staleTimes } from "@/lib/query-stale-times"

/**
 * The signed-in human (`GET /humans/me`). One cache entry for every screen:
 * the session gate, My Profile and the events pages all read it. Profile
 * edits write the response back into it, sign-in invalidates it and sign-out
 * clears the cache, so a long staleTime never shows another person's data.
 */
export const currentHumanQueryOptions = () =>
  queryOptions({
    queryKey: queryKeys.profile.current,
    queryFn: () => HumansService.getCurrentHumanInfo(),
    staleTime: staleTimes.session,
  })
