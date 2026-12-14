import type { NextRequest } from "next/server"
import { resetTenantLookupCache } from "./lib/tenant-lookup"
import { proxy } from "./proxy"

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function makeRequest(url: string, host: string): NextRequest {
  const parsedUrl = new URL(url)
  const req = new Request(url, { headers: { host } })
  // NextRequest adds a nextUrl property that mirrors the parsed URL.
  Object.defineProperty(req, "nextUrl", { value: parsedUrl, writable: false })
  return req as unknown as NextRequest
}

// ---------------------------------------------------------------------------
// Mocks
// ---------------------------------------------------------------------------

vi.mock("./lib/tenant-resolution", () => ({
  resolveHostname: (host: string) => {
    if (host.startsWith("tickets.example.com")) {
      return { isCustomDomain: true, slug: null }
    }
    return { isCustomDomain: false, slug: "festival" }
  },
}))

const mockFetch = vi.fn()
vi.stubGlobal("fetch", mockFetch)

vi.mock("next/server", async (importOriginal) => {
  const actual = await importOriginal<typeof import("next/server")>()
  return {
    ...actual,
    NextResponse: {
      next: vi.fn((opts?: unknown) => ({ type: "next", opts })),
      rewrite: vi.fn((url: URL, opts?: unknown) => ({
        type: "rewrite",
        url,
        opts,
      })),
      redirect: vi.fn((url: URL, status?: number) => ({
        type: "redirect",
        url,
        status,
      })),
    },
  }
})

// ---------------------------------------------------------------------------
// Test setup
// ---------------------------------------------------------------------------

beforeEach(() => {
  mockFetch.mockReset()
  resetTenantLookupCache()
})

// ---------------------------------------------------------------------------
// Scenario M-4: portal mode — no rewrite
// ---------------------------------------------------------------------------

describe("portal mode tenant", () => {
  beforeEach(() => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        id: "tenant-1",
        slug: "festival",
        landing_mode: "portal",
        active_popup_slug: null,
      }),
    })
  })

  it("M-4: does not rewrite root request in portal mode", async () => {
    const req = makeRequest(
      "https://tickets.example.com/",
      "tickets.example.com",
    )
    const result = (await proxy(req)) as unknown as { type: string }

    expect(result.type).toBe("next")
  })
})

// ---------------------------------------------------------------------------
// Scenario M-1 + M-2: checkout mode + active popup
// ---------------------------------------------------------------------------

describe("checkout mode with active popup", () => {
  beforeEach(() => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        id: "tenant-1",
        slug: "festival",
        landing_mode: "checkout",
        active_popup_slug: "summer-fest",
      }),
    })
  })

  it("M-1: rewrites / to the canonical checkout flow", async () => {
    const req = makeRequest(
      "https://tickets.example.com/",
      "tickets.example.com",
    )
    const result = (await proxy(req)) as unknown as { type: string; url: URL }

    expect(result.type).toBe("rewrite")
    expect(result.url.pathname).toBe("/checkout/summer-fest/checkout")
  })

  it("M-1b: preserves the query string when rewriting to the canonical checkout flow", async () => {
    // A ?lang= deep link lands on the custom-domain root. Dropping the query
    // here strips the language before SSR and the client ever see it, so the
    // checkout silently falls back to the popup default_language.
    const req = makeRequest(
      "https://tickets.example.com/?lang=en&utm_source=newsletter",
      "tickets.example.com",
    )
    const result = (await proxy(req)) as unknown as { type: string; url: URL }

    expect(result.type).toBe("rewrite")
    expect(result.url.pathname).toBe("/checkout/summer-fest/checkout")
    expect(result.url.search).toBe("?lang=en&utm_source=newsletter")
  })

  it("M-2: rewrites /thank-you to /checkout/summer-fest/thank-you preserving query", async () => {
    const req = makeRequest(
      "https://tickets.example.com/thank-you?payment_id=42",
      "tickets.example.com",
    )
    const result = (await proxy(req)) as unknown as { type: string; url: URL }

    expect(result.type).toBe("rewrite")
    expect(result.url.pathname).toBe("/checkout/summer-fest/thank-you")
    expect(result.url.search).toBe("?payment_id=42")
  })

  it("passes through /checkout/* paths without double-rewriting", async () => {
    const req = makeRequest(
      "https://tickets.example.com/checkout/summer-fest",
      "tickets.example.com",
    )
    const result = (await proxy(req)) as unknown as { type: string }

    expect(result.type).toBe("next")
  })
})

// ---------------------------------------------------------------------------
// Scenario M-3: checkout mode + no active popup → /coming-soon
// ---------------------------------------------------------------------------

describe("checkout mode with no active popup", () => {
  beforeEach(() => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        id: "tenant-1",
        slug: "festival",
        landing_mode: "checkout",
        active_popup_slug: null,
      }),
    })
  })

  it("M-3: rewrites / to /coming-soon when no active popup", async () => {
    const req = makeRequest(
      "https://tickets.example.com/",
      "tickets.example.com",
    )
    const result = (await proxy(req)) as unknown as { type: string; url: URL }

    expect(result.type).toBe("rewrite")
    expect(result.url.pathname).toBe("/coming-soon")
  })

  it("M-3b: preserves the query string when rewriting / to /coming-soon", async () => {
    const req = makeRequest(
      "https://tickets.example.com/?lang=en",
      "tickets.example.com",
    )
    const result = (await proxy(req)) as unknown as { type: string; url: URL }

    expect(result.type).toBe("rewrite")
    expect(result.url.pathname).toBe("/coming-soon")
    expect(result.url.search).toBe("?lang=en")
  })

  it("passes through non-root paths in no-popup checkout mode", async () => {
    const req = makeRequest(
      "https://tickets.example.com/coming-soon",
      "tickets.example.com",
    )
    const result = (await proxy(req)) as unknown as { type: string }

    expect(result.type).toBe("next")
  })
})

// ---------------------------------------------------------------------------
// Scenario M-6: headers injected for all custom domain requests
// ---------------------------------------------------------------------------

describe("header injection", () => {
  it("M-6: injects x-landing-mode and x-active-popup-slug alongside existing headers", async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        id: "tenant-1",
        slug: "festival",
        landing_mode: "checkout",
        active_popup_slug: "summer-fest",
      }),
    })

    const req = makeRequest(
      "https://tickets.example.com/other-page",
      "tickets.example.com",
    )
    const result = (await proxy(req)) as unknown as {
      type: string
      opts: { request?: { headers: Headers } }
    }

    // /other-page is not a rewrite target — we get a next() response with headers
    expect(result.type).toBe("next")
    const h = result.opts?.request?.headers
    expect(h?.get("x-landing-mode")).toBe("checkout")
    expect(h?.get("x-active-popup-slug")).toBe("summer-fest")
    expect(h?.get("x-tenant-id")).toBe("tenant-1")
    expect(h?.get("x-tenant-slug")).toBe("festival")
  })
})

// ---------------------------------------------------------------------------
// Non-custom-domain: pass-through without API call
// ---------------------------------------------------------------------------

describe("non-custom-domain request", () => {
  it("returns next() immediately without calling the API", async () => {
    const req = makeRequest("https://festival.myapp.com/", "festival.myapp.com")
    await proxy(req)

    expect(mockFetch).not.toHaveBeenCalled()
  })
})

// ---------------------------------------------------------------------------
// Tenant lookup caching
// ---------------------------------------------------------------------------

describe("tenant lookup caching", () => {
  it("resolves the same host through the backend once across requests", async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        id: "tenant-1",
        slug: "festival",
        landing_mode: "portal",
        active_popup_slug: null,
      }),
    })

    for (const path of ["/", "/portal", "/portal/festival?_rsc=abc"]) {
      await proxy(
        makeRequest(
          `https://tickets.example.com${path}`,
          "tickets.example.com",
        ),
      )
    }

    expect(mockFetch).toHaveBeenCalledTimes(1)
    expect(String(mockFetch.mock.calls[0]?.[0])).toMatch(
      /\/tenants\/public\/by-domain\/tickets\.example\.com$/,
    )
  })

  it("caches a not-found host briefly and passes through", async () => {
    mockFetch.mockResolvedValue({
      ok: false,
      status: 404,
      json: async () => ({}),
    })

    const first = (await proxy(
      makeRequest("https://tickets.example.com/", "tickets.example.com"),
    )) as unknown as { type: string; opts?: unknown }
    await proxy(
      makeRequest("https://tickets.example.com/", "tickets.example.com"),
    )

    expect(first.type).toBe("next")
    expect(first.opts).toBeUndefined()
    expect(mockFetch).toHaveBeenCalledTimes(1)
  })

  it("passes through without caching when the backend fails", async () => {
    mockFetch.mockRejectedValueOnce(new TypeError("fetch failed"))
    const failed = (await proxy(
      makeRequest("https://tickets.example.com/", "tickets.example.com"),
    )) as unknown as { type: string }
    expect(failed.type).toBe("next")

    mockFetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        id: "tenant-1",
        slug: "festival",
        landing_mode: "portal",
        active_popup_slug: null,
      }),
    })
    const recovered = (await proxy(
      makeRequest("https://tickets.example.com/", "tickets.example.com"),
    )) as unknown as { type: string; opts?: { request: { headers: Headers } } }
    expect(recovered.opts?.request.headers.get("x-tenant-slug")).toBe(
      "festival",
    )
    expect(mockFetch).toHaveBeenCalledTimes(2)
  })
})

// ---------------------------------------------------------------------------
// Popup checkout alias
// ---------------------------------------------------------------------------

describe("popup checkout alias", () => {
  function routeFetch(primaryStatus: number) {
    mockFetch.mockImplementation(async (url: string) => {
      if (url.includes("/primary")) {
        return {
          ok: primaryStatus === 200,
          status: primaryStatus,
          json: async () => ({ flow_slug: "main-store" }),
        }
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({
          id: "tenant-1",
          slug: "festival",
          landing_mode: "portal",
          active_popup_slug: null,
        }),
      }
    })
  }

  it("answers /checkout/{popupSlug} with a 307 to the primary flow", async () => {
    routeFetch(200)
    const result = (await proxy(
      makeRequest(
        "https://festival.edgeos.world/checkout/summer-fest?lang=es",
        "festival.edgeos.world",
      ),
    )) as unknown as { type: string; status: number; url: URL }

    expect(result.type).toBe("redirect")
    expect(result.status).toBe(307)
    expect(result.url.toString()).toBe(
      "https://festival.edgeos.world/checkout/summer-fest/main-store?lang=es",
    )
    const primaryCall = mockFetch.mock.calls.find(([url]) =>
      String(url).includes("/primary"),
    )
    expect(String(primaryCall?.[0])).toMatch(
      /\/api\/v1\/checkout\/summer-fest\/primary$/,
    )
    expect(primaryCall?.[1]?.headers?.["X-Tenant-Id"]).toBe("tenant-1")
  })

  it("falls through to the page when there is no primary flow", async () => {
    routeFetch(404)
    const result = (await proxy(
      makeRequest(
        "https://festival.edgeos.world/checkout/summer-fest",
        "festival.edgeos.world",
      ),
    )) as unknown as { type: string }

    expect(result.type).toBe("next")
  })

  it("does no lookup on other paths", async () => {
    await proxy(
      makeRequest(
        "https://festival.edgeos.world/portal/summer-fest",
        "festival.edgeos.world",
      ),
    )
    await proxy(
      makeRequest(
        "https://festival.edgeos.world/checkout/summer-fest/main-store",
        "festival.edgeos.world",
      ),
    )

    expect(mockFetch).not.toHaveBeenCalled()
  })
})
