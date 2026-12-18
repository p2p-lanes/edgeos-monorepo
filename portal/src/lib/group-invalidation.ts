import type { QueryClient } from "@tanstack/react-query"
import { queryKeys } from "@/lib/query-keys"

/**
 * Refresh every cached list of the person's groups: the sidebar/profile list
 * and the private-event group picker (all popups). Call it after anything
 * that can change a group's record or the person's membership.
 */
export function invalidateMyGroups(client: QueryClient): Promise<void> {
  return Promise.all([
    client.invalidateQueries({ queryKey: queryKeys.groups.mine() }),
    client.invalidateQueries({ queryKey: ["my-groups-private"] }),
  ]).then(() => undefined)
}
