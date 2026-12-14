import { resetTenantLookupCache } from "./tenant-lookup"
import { resolveTenantForHost } from "./tenant-metadata"

vi.mock("next/headers", () => ({ headers: vi.fn() }))

const mockFetch = vi.fn()
vi.stubGlobal("fetch", mockFetch)

function respond(routes: Record<string, unknown>) {
  mockFetch.mockImplementation(async (url: string) => {
    const path = new URL(url).pathname.replace("/api/v1/tenants/public/", "")
    const body = routes[path]
    return body
      ? { ok: true, status: 200, json: async () => body }
      : { ok: false, status: 404, json: async () => ({}) }
  })
}

function calledPaths(): string[] {
  return mockFetch.mock.calls.map(([url]) =>
    new URL(String(url)).pathname.replace("/api/v1/tenants/public/", ""),
  )
}

const amanita = { id: "t-amanita", slug: "amanita", name: "Amanita" }
const demo = { id: "t-demo", slug: "demo", name: "Demo" }

beforeEach(() => {
  mockFetch.mockReset()
  resetTenantLookupCache()
})

afterEach(() => {
  vi.unstubAllEnvs()
})

describe("resolveTenantForHost with custom domains disabled", () => {
  it("resolves a platform subdomain by slug", async () => {
    respond({ demo })

    expect(await resolveTenantForHost("demo.localhost:3000")).toEqual(demo)
    expect(await resolveTenantForHost("demo.localhost:3000")).toEqual(demo)
    expect(calledPaths()).toEqual(["demo"])
  })

  it("falls back to by-domain for a custom domain that is also a subdomain, and caches both answers", async () => {
    respond({ "by-domain/entradas.dev.edgeos.world": amanita })

    for (let i = 0; i < 10; i++) {
      expect(await resolveTenantForHost("entradas.dev.edgeos.world")).toEqual(
        amanita,
      )
    }
    // One slug miss (cached briefly) and one by-domain hit, not one per load.
    expect(calledPaths()).toEqual([
      "entradas",
      "by-domain/entradas.dev.edgeos.world",
    ])
  })

  it("returns null for an unknown host and caches the misses", async () => {
    respond({})

    expect(await resolveTenantForHost("nope.example.com")).toBeNull()
    expect(await resolveTenantForHost("nope.example.com")).toBeNull()
    expect(calledPaths()).toEqual(["nope", "by-domain/nope.example.com"])
  })

  it("makes no call when the host has no subdomain", async () => {
    expect(await resolveTenantForHost("localhost:3000")).toBeNull()
    expect(mockFetch).not.toHaveBeenCalled()
  })
})

describe("resolveTenantForHost with custom domains enabled", () => {
  beforeEach(() => {
    vi.stubEnv("CUSTOM_DOMAINS_ENABLED", "true")
  })

  it("resolves every host by domain, once per TTL", async () => {
    respond({ "by-domain/entradas.dev.edgeos.world": amanita })

    expect(await resolveTenantForHost("entradas.dev.edgeos.world")).toEqual(
      amanita,
    )
    expect(await resolveTenantForHost("entradas.dev.edgeos.world")).toEqual(
      amanita,
    )
    expect(calledPaths()).toEqual(["by-domain/entradas.dev.edgeos.world"])
  })

  it("does not fall back to the slug when the domain is unknown", async () => {
    respond({ demo })

    expect(await resolveTenantForHost("demo.unknown.com")).toBeNull()
    expect(calledPaths()).toEqual(["by-domain/demo.unknown.com"])
  })
})
