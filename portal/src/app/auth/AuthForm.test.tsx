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

vi.mock("@/providers/tenantProvider", () => ({
  useTenant: () => ({ tenantId: "tenant-1", tenant: null }),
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
    mocks.humanLogin.mockReset()
    mocks.humanAuthenticate.mockReset()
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
})
