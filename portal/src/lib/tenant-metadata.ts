import { headers } from "next/headers"
import { cache } from "react"
import type { TenantPublic } from "@/client"
import { lookupTenantByDomain, lookupTenantBySlug } from "@/lib/tenant-lookup"
import { resolveHostname } from "@/lib/tenant-resolution"

/**
 * Resolve the tenant behind a request host on the server.
 *
 * - Custom domains enabled: the backend resolves every host by domain, as
 *   the proxy does. Same cache key as the proxy, so this is a memory hit.
 * - Custom domains disabled: the leftmost label is the tenant slug. When no
 *   tenant has that slug, fall back to the by-domain lookup, so a custom
 *   domain that is itself a subdomain (e.g. `entradas.dev.edgeos.world`)
 *   still resolves.
 *
 * Both lookups are cached (misses briefly), so repeated requests for an
 * unknown host don't each reach the backend. Throws when the backend could
 * not answer.
 */
export async function resolveTenantForHost(
  host: string,
): Promise<TenantPublic | null> {
  const { slug, isCustomDomain } = resolveHostname(host)
  if (isCustomDomain) return lookupTenantByDomain(host)
  if (!slug) return null
  return (await lookupTenantBySlug(slug)) ?? lookupTenantByDomain(host)
}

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
