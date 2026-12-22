import { fireEvent, screen, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { renderWithQueryClient } from "@/test/query"

const mocks = vi.hoisted(() => ({
  humanLogin: vi.fn(),
  humanAuthenticate: vi.fn(),
  replace: vi.fn(),
}))

vi.mock("next/navigation", async () => {
  const { createRouterMock } = await import("@/test/navigation")
  return {
    useRouter: () => createRouterMock({ replace: mocks.replace }),
    useSearchParams: () => new URLSearchParams(),
  }
})

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

let tenant: { name: string; logo_url?: string | null } | null = null
let resolvedTheme: Record<string, unknown> = {}

vi.mock("@/providers/tenantProvider", () => ({
  useTenant: () => ({ tenantId: "tenant-1", tenant }),
}))

vi.mock("@/providers/themeProvider", () => ({
  useResolvedTheme: () => resolvedTheme,
}))

vi.mock("@/client", () => ({
  ApiError: class ApiError extends Error {
    status = 500
  },
  AuthService: {
    humanLogin: mocks.humanLogin,
    humanAuthenticate: mocks.humanAuthenticate,
  },
}))

import AuthForm from "./AuthForm"

function submitEmail(value: string) {
  fireEvent.change(screen.getByPlaceholderText("auth.email_placeholder"), {
    target: { value },
  })
  fireEvent.click(screen.getByRole("button", { name: "common.continue" }))
}

describe("AuthForm", () => {
  beforeEach(() => {
    tenant = null
    resolvedTheme = {}
    mocks.humanLogin.mockReset()
    mocks.humanAuthenticate.mockReset()
    mocks.replace.mockReset()
  })

  async function verifyCode() {
    mocks.humanLogin.mockResolvedValue({})
    submitEmail("ada@example.com")
    await screen.findByText("auth.enter_verification_code")
    fireEvent.change(screen.getByPlaceholderText("000000"), {
      target: { value: "123456" },
    })
    fireEvent.click(screen.getByRole("button", { name: "common.verify" }))
  }

  it("stores the token and leaves the redirect to the auth page", async () => {
    localStorage.clear()
    const authChanges = vi.fn()
    window.addEventListener("auth-change", authChanges)
    mocks.humanAuthenticate.mockResolvedValue({ access_token: "new-token" })
    renderWithQueryClient(<AuthForm />)

    await verifyCode()

    await waitFor(() => expect(localStorage.getItem("token")).toBe("new-token"))
    // The page redirects once it sees the session; the form must not too.
    expect(authChanges).toHaveBeenCalledOnce()
    expect(mocks.replace).not.toHaveBeenCalled()
    window.removeEventListener("auth-change", authChanges)
  })

  it("does nothing more when signing in replaced another person's session", async () => {
    const reload = vi.fn()
    vi.stubGlobal("location", { ...window.location, reload })
    localStorage.setItem("token", "previous-token")
    mocks.humanAuthenticate.mockResolvedValue({ access_token: "new-token" })
    renderWithQueryClient(<AuthForm />)

    try {
      await verifyCode()

      await waitFor(() => expect(reload).toHaveBeenCalledOnce())
      expect(mocks.replace).not.toHaveBeenCalled()
    } finally {
      localStorage.clear()
      vi.unstubAllGlobals()
    }
  })

  // Browser-valid (type="email" accepts it) but without a TLD, so only the
  // form's own check rejects it.
  it("shows the invalid-email message and sends nothing", async () => {
    renderWithQueryClient(<AuthForm />)

    submitEmail("ada@example")

    expect(await screen.findByText("auth.invalid_email")).toBeTruthy()
    expect(mocks.humanLogin).not.toHaveBeenCalled()
  })

  it("requests a code for a valid email and moves to the code step", async () => {
    mocks.humanLogin.mockResolvedValue({})
    renderWithQueryClient(<AuthForm />)

    submitEmail("Ada@Example.com")

    await waitFor(() =>
      expect(mocks.humanLogin).toHaveBeenCalledWith({
        requestBody: { tenant_id: "tenant-1", email: "ada@example.com" },
      }),
    )
    expect(await screen.findByText("auth.enter_verification_code")).toBeTruthy()
    const verify = screen.getByRole("button", { name: "common.verify" })
    expect((verify as HTMLButtonElement).disabled).toBe(true)

    fireEvent.change(screen.getByPlaceholderText("000000"), {
      target: { value: "12a34" },
    })
    expect((verify as HTMLButtonElement).disabled).toBe(true)
  })

  describe("logo", () => {
    it("shows the theme's light logo instead of the empty placeholder", () => {
      tenant = { name: "Edge City", logo_url: null }
      resolvedTheme = {
        branding: { logo_light_url: "https://cdn.example.com/light.png" },
      }

      renderWithQueryClient(<AuthForm />)

      const logo = screen.getByRole("img", { name: "Edge City" })
      expect((logo as HTMLImageElement).src).toMatch(/light\.png/)
    })

    it("uses the dark logo on dark themes", () => {
      tenant = { name: "Edge City", logo_url: "https://cdn.example.com/t.png" }
      resolvedTheme = {
        colors: { mode: "dark" },
        branding: {
          logo_light_url: "https://cdn.example.com/light.png",
          logo_dark_url: "https://cdn.example.com/dark.png",
        },
      }

      renderWithQueryClient(<AuthForm />)

      const logo = screen.getByRole("img", { name: "Edge City" })
      expect((logo as HTMLImageElement).src).toMatch(/dark\.png/)
    })

    it("falls back to the organization logo", () => {
      tenant = { name: "Edge City", logo_url: "https://cdn.example.com/t.png" }

      renderWithQueryClient(<AuthForm />)

      const logo = screen.getByRole("img", { name: "Edge City" })
      expect((logo as HTMLImageElement).src).toMatch(/t\.png/)
    })
  })

  it("marks the headline and inputs with their Custom CSS hooks", () => {
    resolvedTheme = { branding: { login_headline: "Welcome to Goa" } }

    renderWithQueryClient(<AuthForm />)

    expect(
      document.querySelector('[data-edgeos-part="page-title"]')?.textContent,
    ).toBe("Welcome to Goa")
    expect(
      screen
        .getByPlaceholderText("auth.email_placeholder")
        .getAttribute("data-edgeos-part"),
    ).toBe("input")
  })
})
