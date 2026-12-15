import { fetchPrimaryCheckoutFlowSlug } from "@/lib/checkout-primary"
import { resolveTenantForHost } from "@/lib/tenant-lookup"
import {
  matchCheckoutAlias,
  resolveCheckoutAliasRedirect,
} from "./checkout-alias"

vi.mock("@/lib/checkout-primary", () => ({
  fetchPrimaryCheckoutFlowSlug: vi.fn(),
}))
vi.mock("@/lib/tenant-lookup", () => ({
  resolveTenantForHost: vi.fn(),
}))

const mockPrimary = vi.mocked(fetchPrimaryCheckoutFlowSlug)
const mockTenant = vi.mocked(resolveTenantForHost)

beforeEach(() => {
  mockPrimary.mockReset()
  mockTenant.mockReset()
  mockTenant.mockResolvedValue({ id: "tenant-1" } as never)
  mockPrimary.mockResolvedValue("main-store")
})

describe("matchCheckoutAlias", () => {
  it("matches only /checkout/{popupSlug}", () => {
    expect(matchCheckoutAlias("/checkout/summer-fest")).toBe("summer-fest")
    expect(matchCheckoutAlias("/checkout/caf%C3%A9")).toBe("café")
    expect(matchCheckoutAlias("/checkout")).toBeNull()
    expect(matchCheckoutAlias("/checkout/")).toBeNull()
    expect(matchCheckoutAlias("/checkout/summer-fest/main")).toBeNull()
    expect(matchCheckoutAlias("/checkout/summer-fest/")).toBeNull()
    expect(matchCheckoutAlias("/portal/summer-fest")).toBeNull()
    expect(matchCheckoutAlias("/summer-fest")).toBeNull()
  })

  it("leaves static checkout routes alone", () => {
    expect(matchCheckoutAlias("/checkout/success")).toBeNull()
  })

  it("ignores a malformed escape", () => {
    expect(matchCheckoutAlias("/checkout/%E0%A4%A")).toBeNull()
  })
})

describe("resolveCheckoutAliasRedirect", () => {
  const host = "demo.example.com"

  it("redirects to the primary flow, keeping the query string as is", async () => {
    const target = await resolveCheckoutAliasRedirect(
      new URL(
        "https://demo.example.com/checkout/summer-fest?lang=es&utm_source=newsletter&sig=signed%20value&tag=one&tag=two",
      ),
      host,
    )

    expect(mockTenant).toHaveBeenCalledWith(host)
    expect(mockPrimary).toHaveBeenCalledWith("summer-fest", "tenant-1")
    expect(target?.toString()).toBe(
      "https://demo.example.com/checkout/summer-fest/main-store?lang=es&utm_source=newsletter&sig=signed%20value&tag=one&tag=two",
    )
  })

  it("encodes the slugs in the destination path", async () => {
    mockPrimary.mockResolvedValue("tienda principal")
    const target = await resolveCheckoutAliasRedirect(
      new URL("https://demo.example.com/checkout/caf%C3%A9"),
      host,
    )

    expect(mockPrimary).toHaveBeenCalledWith("café", "tenant-1")
    expect(target?.pathname).toBe("/checkout/caf%C3%A9/tienda%20principal")
  })

  it("does no lookup for other paths", async () => {
    expect(
      await resolveCheckoutAliasRedirect(
        new URL("https://demo.example.com/checkout/summer-fest/main-store"),
        host,
      ),
    ).toBeNull()
    expect(
      await resolveCheckoutAliasRedirect(
        new URL("https://demo.example.com/checkout/success"),
        host,
      ),
    ).toBeNull()
    expect(mockTenant).not.toHaveBeenCalled()
    expect(mockPrimary).not.toHaveBeenCalled()
  })

  it("falls through when the host has no tenant", async () => {
    mockTenant.mockResolvedValue(null)
    expect(
      await resolveCheckoutAliasRedirect(
        new URL("https://demo.example.com/checkout/summer-fest"),
        host,
      ),
    ).toBeNull()
    expect(mockPrimary).not.toHaveBeenCalled()
  })

  it("falls through when the tenant lookup fails", async () => {
    mockTenant.mockRejectedValue(new Error("backend down"))
    expect(
      await resolveCheckoutAliasRedirect(
        new URL("https://demo.example.com/checkout/summer-fest"),
        host,
      ),
    ).toBeNull()
  })

  it("falls through when there is no primary flow", async () => {
    mockPrimary.mockResolvedValue(null)
    expect(
      await resolveCheckoutAliasRedirect(
        new URL("https://demo.example.com/checkout/summer-fest"),
        host,
      ),
    ).toBeNull()
  })
})
