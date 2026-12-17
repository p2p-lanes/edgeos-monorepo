import {
  lookupTenantByDomain,
  lookupTenantBySlug,
  normalizeTenantDomain,
  resetTenantLookupCache,
  TENANT_HIT_TTL_MS,
  TENANT_MISS_TTL_MS,
} from "./tenant-lookup"

const mockFetch = vi.fn()
vi.stubGlobal("fetch", mockFetch)

function jsonResponse(status: number, body?: unknown) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  }
}

function tenant(slug: string) {
  return { id: `id-${slug}`, slug, name: slug, custom_domain_active: true }
}

function calledUrls(): string[] {
  return mockFetch.mock.calls.map(([url]) => String(url))
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(new Date("2026-01-01T00:00:00Z"))
  mockFetch.mockReset()
  resetTenantLookupCache()
})

afterEach(() => {
  vi.useRealTimers()
})

describe("normalizeTenantDomain", () => {
  it("drops the port and lowercases the host", () => {
    expect(normalizeTenantDomain("Tickets.Example.COM:3000")).toBe(
      "tickets.example.com",
    )
    expect(normalizeTenantDomain("demo.localhost")).toBe("demo.localhost")
    expect(normalizeTenantDomain("")).toBeNull()
  })
})

describe("lookupTenantByDomain", () => {
  it("calls the backend once per TTL for the same host", async () => {
    mockFetch.mockResolvedValue(jsonResponse(200, tenant("festival")))

    await lookupTenantByDomain("tickets.example.com")
    await lookupTenantByDomain("tickets.example.com:443")
    await lookupTenantByDomain("TICKETS.example.com")
    expect(mockFetch).toHaveBeenCalledTimes(1)
    expect(calledUrls()[0]).toMatch(
      /\/api\/v1\/tenants\/public\/by-domain\/tickets\.example\.com$/,
    )

    vi.advanceTimersByTime(TENANT_HIT_TTL_MS)
    await lookupTenantByDomain("tickets.example.com")
    expect(mockFetch).toHaveBeenCalledTimes(2)
  })

  it("deduplicates concurrent lookups for the same host", async () => {
    mockFetch.mockResolvedValue(jsonResponse(200, tenant("festival")))

    const results = await Promise.all([
      lookupTenantByDomain("tickets.example.com"),
      lookupTenantByDomain("tickets.example.com"),
      lookupTenantByDomain("tickets.example.com"),
    ])
    expect(results.map((r) => r?.slug)).toEqual([
      "festival",
      "festival",
      "festival",
    ])
    expect(mockFetch).toHaveBeenCalledTimes(1)
  })

  it("never answers one host with another host's tenant", async () => {
    mockFetch.mockImplementation(async (url: string) =>
      url.endsWith("/a.example.com")
        ? jsonResponse(200, tenant("a"))
        : jsonResponse(200, tenant("b")),
    )

    expect((await lookupTenantByDomain("a.example.com"))?.slug).toBe("a")
    expect((await lookupTenantByDomain("b.example.com"))?.slug).toBe("b")
    expect((await lookupTenantByDomain("a.example.com"))?.slug).toBe("a")
    expect(mockFetch).toHaveBeenCalledTimes(2)
  })

  it("keeps domain and slug lookups apart", async () => {
    mockFetch.mockImplementation(async (url: string) =>
      url.includes("/by-domain/")
        ? jsonResponse(200, tenant("from-domain"))
        : jsonResponse(200, tenant("from-slug")),
    )

    expect((await lookupTenantByDomain("demo"))?.slug).toBe("from-domain")
    expect((await lookupTenantBySlug("demo"))?.slug).toBe("from-slug")
    expect(mockFetch).toHaveBeenCalledTimes(2)
  })

  it("caches a 404 only for the short miss TTL", async () => {
    mockFetch.mockResolvedValue(jsonResponse(404))

    expect(await lookupTenantByDomain("new.example.com")).toBeNull()
    expect(await lookupTenantByDomain("new.example.com")).toBeNull()
    expect(mockFetch).toHaveBeenCalledTimes(1)

    vi.advanceTimersByTime(TENANT_MISS_TTL_MS)
    mockFetch.mockResolvedValue(jsonResponse(200, tenant("new")))
    expect((await lookupTenantByDomain("new.example.com"))?.slug).toBe("new")
    expect(mockFetch).toHaveBeenCalledTimes(2)
  })

  it("treats a suspended tenant (403) as a short-lived miss", async () => {
    mockFetch.mockResolvedValue(jsonResponse(403))

    expect(await lookupTenantByDomain("paused.example.com")).toBeNull()
    expect(await lookupTenantByDomain("paused.example.com")).toBeNull()
    expect(mockFetch).toHaveBeenCalledTimes(1)
  })

  it("does not cache backend errors", async () => {
    mockFetch.mockResolvedValueOnce(jsonResponse(503))
    await expect(lookupTenantByDomain("tickets.example.com")).rejects.toThrow()

    mockFetch.mockRejectedValueOnce(new TypeError("fetch failed"))
    await expect(lookupTenantByDomain("tickets.example.com")).rejects.toThrow()

    mockFetch.mockResolvedValueOnce(jsonResponse(200, tenant("festival")))
    expect((await lookupTenantByDomain("tickets.example.com"))?.slug).toBe(
      "festival",
    )
    expect(mockFetch).toHaveBeenCalledTimes(3)
  })

  it("skips the backend for an empty host", async () => {
    expect(await lookupTenantByDomain("")).toBeNull()
    expect(mockFetch).not.toHaveBeenCalled()
  })
})

describe("lookupTenantBySlug", () => {
  it("caches by slug", async () => {
    mockFetch.mockResolvedValue(jsonResponse(200, tenant("demo")))

    await lookupTenantBySlug("demo")
    await lookupTenantBySlug("demo")
    expect(mockFetch).toHaveBeenCalledTimes(1)
    expect(calledUrls()[0]).toMatch(/\/api\/v1\/tenants\/public\/demo$/)
  })
})
