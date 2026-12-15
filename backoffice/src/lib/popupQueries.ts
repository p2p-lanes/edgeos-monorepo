import { PopupsService } from "@/client"

/**
 * The organization's gatherings (first 100), as the workspace selector, the
 * header badge and the assistant use them. They share this one query so a
 * page load fetches the list once. The tenant is in the key because a
 * superadmin switches organizations without reloading; the request itself
 * is scoped by the X-Tenant-Id header.
 */
export function popupListQueryOptions(tenantId: string | null) {
  return {
    queryKey: ["popups", tenantId] as const,
    queryFn: () => PopupsService.listPopups({ skip: 0, limit: 100 }),
  }
}
