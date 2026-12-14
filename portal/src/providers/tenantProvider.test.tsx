import { render, screen, waitFor } from "@testing-library/react"
import { useEffect } from "react"
import { renderToString } from "react-dom/server"
import type { TenantPublic } from "@/client"
import { TenantsService } from "@/client"
import { TenantProvider, useTenant } from "./tenantProvider"

vi.mock("@/components/ui/Loader", () => ({
  Loader: () => <div data-testid="tenant-loader" />,
}))

const tenant = {
  id: "tenant-1",
  slug: "demo",
  name: "Demo",
  custom_domain_active: false,
} as TenantPublic

function Probe() {
  const { tenant, tenantId, tenantSlug, isLoading } = useTenant()
  return (
    <div data-testid="probe">
      {`${tenant?.name}|${tenantId}|${tenantSlug}|${isLoading}`}
    </div>
  )
}

describe("TenantProvider", () => {
  beforeEach(() => {
    localStorage.clear()
    vi.restoreAllMocks()
  })

  it("renders with the server tenant on the first render, without fetching", () => {
    const fetchBySlug = vi.spyOn(TenantsService, "getTenantBySlug")

    render(
      <TenantProvider initialTenant={tenant}>
        <Probe />
      </TenantProvider>,
    )

    expect(screen.queryByTestId("tenant-loader")).toBeNull()
    expect(screen.getByTestId("probe").textContent).toBe(
      "Demo|tenant-1|demo|false",
    )
    expect(localStorage.getItem("portal_tenant_id")).toBe("tenant-1")
    expect(fetchBySlug).not.toHaveBeenCalled()
  })

  it("keeps the children out of the server render", () => {
    const html = renderToString(
      <TenantProvider initialTenant={tenant}>
        <Probe />
      </TenantProvider>,
    )

    expect(html).toContain("tenant-loader")
    expect(html).not.toContain("probe")
  })

  it("stores the tenant id before child effects run", () => {
    let seenInChildEffect: string | null = null
    function ChildEffect() {
      useEffectOnce(() => {
        seenInChildEffect = localStorage.getItem("portal_tenant_id")
      })
      return null
    }

    render(
      <TenantProvider initialTenant={tenant}>
        <ChildEffect />
      </TenantProvider>,
    )

    expect(seenInChildEffect).toBe("tenant-1")
  })

  it("falls back to the client-side lookup when the server had no tenant", async () => {
    const fetchBySlug = vi
      .spyOn(TenantsService, "getTenantBySlug")
      .mockResolvedValue(tenant)

    render(
      <TenantProvider
        initialTenant={null}
        initialTenantId="tenant-1"
        initialTenantSlug="demo"
      >
        <Probe />
      </TenantProvider>,
    )

    expect(screen.getByTestId("tenant-loader")).toBeTruthy()
    await waitFor(() =>
      expect(screen.getByTestId("probe").textContent).toBe(
        "Demo|tenant-1|demo|false",
      ),
    )
    expect(fetchBySlug).toHaveBeenCalledWith({ slug: "demo" })
  })
})

function useEffectOnce(fn: () => void) {
  // biome-ignore lint/correctness/useExhaustiveDependencies: run once on mount
  useEffect(fn, [])
}
