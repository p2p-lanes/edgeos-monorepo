/**
 * Server-side tenant lookups (proxy, layouts, metadata) behind a shared
 * in-memory cache.
 *
 * The portal resolves the tenant from the host on every request: in the
 * proxy, in `generateMetadata` and in the root layout. Without a cache each
 * navigation (and each RSC prefetch) costs one or more backend round trips
 * for data that changes very rarely.
 *
 * - Found tenants are cached for `TENANT_HIT_TTL_MS`.
 * - "Not found" / "not available" (404, 403) is cached for the shorter
 *   `TENANT_MISS_TTL_MS`, so a newly configured domain shows up quickly.
 * - Any other failure (5xx, network) is not cached at all; concurrent callers
 *   still share the single in-flight request.
 *
 * Keys are the exact value sent to the backend (normalized domain, or slug),
 * namespaced by lookup kind, so one host can never be answered with another
 * host's tenant.
 *
 * The cache lives on `globalThis` because the proxy and the App Router are
 * compiled into separate bundles: a plain module-level variable would give
 * each bundle its own copy. Both run in the same Node.js process (Next 16
 * always runs `proxy.ts` on the Node.js runtime), so a global is shared.
 */

import type { TenantPublic } from "@/client"
import { resolveHostname } from "@/lib/tenant-resolution"
import { createTtlCache, type TtlCache } from "@/lib/ttl-cache"

export const TENANT_HIT_TTL_MS = 60_000
export const TENANT_MISS_TTL_MS = 10_000
const TENANT_CACHE_MAX_ENTRIES = 1_000

type TenantLookup = TenantPublic | null

const CACHE_SYMBOL = Symbol.for("edgeos.portal.tenantLookupCache")

function tenantCache(): TtlCache<TenantLookup> {
  const store = globalThis as { [CACHE_SYMBOL]?: TtlCache<TenantLookup> }
  let cache = store[CACHE_SYMBOL]
  if (!cache) {
    cache = createTtlCache<TenantLookup>({
      maxEntries: TENANT_CACHE_MAX_ENTRIES,
    })
    store[CACHE_SYMBOL] = cache
  }
  return cache
}

/** Test helper: drop every cached lookup. */
export function resetTenantLookupCache(): void {
  tenantCache().clear()
}

/**
 * Domain identity for a Host header: hostname only (the port is
 * infrastructure), lowercased (hostnames are case-insensitive).
 */
export function normalizeTenantDomain(host: string): string | null {
  const domain = (host.split(":")[0] ?? "").trim().toLowerCase()
  return domain || null
}

function apiBase(): string {
  const base = process.env.NEXT_PUBLIC_API_URL
  if (!base) throw new Error("NEXT_PUBLIC_API_URL is not configured")
  return base
}

class TenantLookupError extends Error {
  constructor(readonly status: number) {
    super(`Tenant lookup failed with status ${status}`)
    this.name = "TenantLookupError"
  }
}

async function fetchTenant(path: string): Promise<TenantLookup> {
  const res = await fetch(`${apiBase()}/api/v1/tenants/public/${path}`, {
    // This module is the cache layer; keep Next's fetch cache out of it.
    cache: "no-store",
  })
  // 404 = unknown host/slug, 403 = suspended tenant: both mean "no tenant to
  // serve" and are answers worth caching briefly.
  if (res.status === 404 || res.status === 403) return null
  if (!res.ok) throw new TenantLookupError(res.status)
  return (await res.json()) as TenantPublic
}

function ttlFor(value: TenantLookup): number {
  return value ? TENANT_HIT_TTL_MS : TENANT_MISS_TTL_MS
}

/**
 * Resolve the tenant behind a host via `GET /tenants/public/by-domain/{domain}`.
 *
 * Returns null when the backend has no (available) tenant for the host.
 * Throws when the backend could not answer (callers decide the fallback).
 */
export function lookupTenantByDomain(host: string): Promise<TenantLookup> {
  const domain = normalizeTenantDomain(host)
  if (!domain) return Promise.resolve(null)
  return tenantCache().get(
    `domain:${domain}`,
    () => fetchTenant(`by-domain/${encodeURIComponent(domain)}`),
    ttlFor,
  )
}

/**
 * Resolve a tenant by slug via `GET /tenants/public/{slug}`.
 *
 * Returns null when the tenant does not exist or is not available.
 * Throws when the backend could not answer.
 */
export function lookupTenantBySlug(slug: string): Promise<TenantLookup> {
  if (!slug) return Promise.resolve(null)
  return tenantCache().get(
    `slug:${slug}`,
    () => fetchTenant(encodeURIComponent(slug)),
    ttlFor,
  )
}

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
