import { headers } from "next/headers"
import { cache } from "react"
import type { TenantPublic } from "@/client"
import { resolveTenantForHost } from "@/lib/tenant-lookup"

/**
 * The current request's tenant, resolved once per server render (layout,
 * `generateMetadata` and pages share it). Null when the host has no tenant
 * or the backend could not answer.
 */
export const resolveRequestTenant = cache(
  async (): Promise<TenantPublic | null> => {
    const headersList = await headers()
    const host = headersList.get("host") ?? ""
    try {
      return await resolveTenantForHost(host)
    } catch (error) {
      console.error("Failed to resolve tenant", { host, error })
      return null
    }
  },
)

/** Resolve the active tenant for SSR metadata (root layout, share previews). */
export function resolveTenantForMetadata(): Promise<TenantPublic | null> {
  return resolveRequestTenant()
}

/** Absolute site origin for metadataBase (og:url resolution). */
export async function getMetadataBase(): Promise<URL | undefined> {
  const headersList = await headers()
  const host = headersList.get("host")
  if (!host) return undefined

  const proto = headersList.get("x-forwarded-proto") ?? "https"
  return new URL(`${proto}://${host}`)
}
