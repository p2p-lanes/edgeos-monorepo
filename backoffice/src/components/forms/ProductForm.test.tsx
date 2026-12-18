/**
 * Tests for ProductForm — ticket-as-first-class-entity (Phase 8.2)
 *
 * Covers:
 * - does NOT render an Attendee Type / attendee_category input for ticket products
 * - renders a requires_check_in toggle switch
 * - requires_check_in defaults to true when category is ticket
 * - create payload includes requires_check_in field
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import type { ReactNode } from "react"
import { beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("@/client", () => ({
  ProductsService: {
    listProductCategories: vi.fn(),
    createProduct: vi.fn(),
    updateProduct: vi.fn(),
    deleteProduct: vi.fn(),
    listProducts: vi.fn(),
  },
  PopupsService: {
    getPopup: vi.fn(),
  },
}))

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => vi.fn(),
}))

vi.mock("@/contexts/WorkspaceContext", () => ({
  useWorkspace: () => ({
    selectedPopupId: "popup-1",
    isContextReady: true,
  }),
}))

vi.mock("@/hooks/useAuth", () => ({
  default: () => ({ isAdmin: true, isOperatorOrAbove: true }),
}))

vi.mock("@/hooks/useCustomToast", () => ({
  default: () => ({
    showSuccessToast: vi.fn(),
    showErrorToast: vi.fn(),
  }),
}))

vi.mock("@/hooks/useUnsavedChanges", () => ({
  useUnsavedChanges: () => ({ state: "unblocked" }),
  UnsavedChangesDialog: () => null,
}))

import { PopupsService, ProductsService } from "@/client"
import { ProductForm } from "./ProductForm"

const mockGetPopup = vi.mocked(PopupsService.getPopup)
const mockListProductCategories = vi.mocked(
  ProductsService.listProductCategories,
)
const mockCreateProduct = vi.mocked(ProductsService.createProduct)
const mockUpdateProduct = vi.mocked(ProductsService.updateProduct)
const mockListProducts = vi.mocked(ProductsService.listProducts)

const POPUP_BASE = {
  id: "popup-1",
  name: "Test Popup",
  slug: "test-popup",
  supported_languages: ["en"],
  default_language: "en",
}

function makeWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
}

function editProduct() {
  return {
    id: "product-existing",
    tenant_id: "tenant-1",
    popup_id: "popup-1",
    name: "Existing product",
    slug: "existing-product",
    price: "50.00",
    category: "other",
    is_active: true,
    exclusive: false,
    insurance_eligible: false,
    requires_check_in: false,
  } as Parameters<typeof ProductForm>[0]["defaultValues"]
}

// RED tests — Phase 8.2: attendee_category removal + requires_check_in toggle
describe("ProductForm — ticket-as-first-class-entity (Phase 8.2)", () => {
  beforeEach(() => {
    vi.clearAllMocks()

    mockListProductCategories.mockResolvedValue([
      "ticket",
      "housing",
      "merch",
    ] as Awaited<ReturnType<typeof ProductsService.listProductCategories>>)

    mockListProducts.mockResolvedValue({
      results: [],
      paging: { offset: 0, limit: 100, total: 0 },
    } as Awaited<ReturnType<typeof ProductsService.listProducts>>)

    mockGetPopup.mockResolvedValue(
      POPUP_BASE as Awaited<ReturnType<typeof PopupsService.getPopup>>,
    )
    mockUpdateProduct.mockResolvedValue(
      editProduct() as Awaited<
        ReturnType<typeof ProductsService.updateProduct>
      >,
    )
  })

  it("does not expose a fulfillment control when creating a product", async () => {
    render(<ProductForm onSuccess={vi.fn()} />, { wrapper: makeWrapper() })

    await screen.findByPlaceholderText(/product name/i)
    expect(
      screen.queryByRole("combobox", { name: /fulfillment type/i }),
    ).not.toBeInTheDocument()
  })

  it.each([
    null,
    "week",
    "full",
  ] as const)("preserves ticket duration %s when only renaming an existing product", async (duration) => {
    const user = userEvent.setup()
    render(
      <ProductForm
        defaultValues={{
          ...editProduct()!,
          category: "ticket",
          duration_type: duration,
        }}
        onSuccess={vi.fn()}
      />,
      { wrapper: makeWrapper() },
    )
    await user.type(
      await screen.findByPlaceholderText(/product name/i),
      " renamed",
    )
    await user.click(screen.getByRole("button", { name: /save changes/i }))
    await waitFor(() => expect(mockUpdateProduct).toHaveBeenCalledOnce())
    expect(mockUpdateProduct.mock.calls[0]?.[0].requestBody.duration_type).toBe(
      duration,
    )
  })

  it("allows clearing a previously specified ticket duration", async () => {
    const user = userEvent.setup()
    render(
      <ProductForm
        defaultValues={{
          ...editProduct()!,
          category: "ticket",
          duration_type: "full",
        }}
        onSuccess={vi.fn()}
      />,
      { wrapper: makeWrapper() },
    )
    await user.click(await screen.findByRole("combobox", { name: "Duration" }))
    await user.click(screen.getByRole("option", { name: "Not specified" }))
    await user.click(screen.getByRole("button", { name: /save changes/i }))
    await waitFor(() => expect(mockUpdateProduct).toHaveBeenCalledOnce())
    expect(
      mockUpdateProduct.mock.calls[0]?.[0].requestBody.duration_type,
    ).toBeNull()
  })

  it("creates a product without a fulfillment payload field", async () => {
    const user = userEvent.setup()
    render(<ProductForm onSuccess={vi.fn()} />, { wrapper: makeWrapper() })
    await user.type(
      await screen.findByPlaceholderText(/product name/i),
      "Untyped",
    )
    await user.type(screen.getByPlaceholderText("100.00"), "50")

    await user.click(screen.getByRole("button", { name: /create product/i }))

    await waitFor(() => expect(mockCreateProduct).toHaveBeenCalledOnce())
    expect(mockCreateProduct.mock.calls[0]?.[0].requestBody).not.toHaveProperty(
      "fulfillment_type",
    )
  })

  it("edits a product without exposing or submitting fulfillment", async () => {
    const user = userEvent.setup()
    render(<ProductForm defaultValues={editProduct()} onSuccess={vi.fn()} />, {
      wrapper: makeWrapper(),
    })
    await user.type(
      await screen.findByPlaceholderText(/product name/i),
      " renamed",
    )
    expect(
      screen.queryByRole("combobox", { name: /fulfillment type/i }),
    ).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: /save changes/i }))

    await waitFor(() => expect(mockUpdateProduct).toHaveBeenCalledOnce())
    expect(mockUpdateProduct.mock.calls[0]?.[0].requestBody).not.toHaveProperty(
      "fulfillment_type",
    )
  })

  it("shows the slug and keeps it when renaming a product", async () => {
    const user = userEvent.setup()
    render(<ProductForm defaultValues={editProduct()} onSuccess={vi.fn()} />, {
      wrapper: makeWrapper(),
    })
    const slug = await screen.findByLabelText("Slug")
    expect(slug).toHaveValue("existing-product")
    await user.type(screen.getByPlaceholderText(/product name/i), " renamed")

    await user.click(screen.getByRole("button", { name: /save changes/i }))

    await waitFor(() => expect(mockUpdateProduct).toHaveBeenCalledOnce())
    expect(mockUpdateProduct.mock.calls[0]?.[0].requestBody).toMatchObject({
      name: "Existing product renamed",
      slug: "existing-product",
    })
  })

  it("submits an edited slug normalized", async () => {
    const user = userEvent.setup()
    render(<ProductForm defaultValues={editProduct()} onSuccess={vi.fn()} />, {
      wrapper: makeWrapper(),
    })
    const slug = await screen.findByLabelText("Slug")
    await user.clear(slug)
    await user.type(slug, "Hoodie Black L")
    await user.tab()
    expect(slug).toHaveValue("hoodie-black-l")

    await user.click(screen.getByRole("button", { name: /save changes/i }))

    await waitFor(() => expect(mockUpdateProduct).toHaveBeenCalledOnce())
    expect(mockUpdateProduct.mock.calls[0]?.[0].requestBody).toMatchObject({
      slug: "hoodie-black-l",
    })
  })

  it("omits the slug on create when left empty", async () => {
    const user = userEvent.setup()
    render(<ProductForm onSuccess={vi.fn()} />, { wrapper: makeWrapper() })
    await user.type(
      await screen.findByPlaceholderText(/product name/i),
      "Size L",
    )
    expect(screen.getByLabelText("Slug")).toHaveAttribute(
      "placeholder",
      "size-l",
    )
    await user.type(screen.getByPlaceholderText("100.00"), "50")

    await user.click(screen.getByRole("button", { name: /create product/i }))

    await waitFor(() => expect(mockCreateProduct).toHaveBeenCalledOnce())
    expect(
      mockCreateProduct.mock.calls[0]?.[0].requestBody.slug,
    ).toBeUndefined()
  })

  it("creates a product with an info note", async () => {
    const user = userEvent.setup()
    render(<ProductForm onSuccess={vi.fn()} />, { wrapper: makeWrapper() })
    await user.type(
      await screen.findByPlaceholderText(/product name/i),
      "Passport pass",
    )
    await user.type(screen.getByPlaceholderText("100.00"), "50")
    await user.type(
      screen.getByLabelText(/info note/i),
      "A passport will be requested.",
    )

    await user.click(screen.getByRole("button", { name: /create product/i }))

    await waitFor(() => expect(mockCreateProduct).toHaveBeenCalledOnce())
    expect(mockCreateProduct.mock.calls[0]?.[0].requestBody).toMatchObject({
      info_note: "A passport will be requested.",
    })
  })

  it("clears an emptied info note with null on edit", async () => {
    const user = userEvent.setup()
    render(
      <ProductForm
        defaultValues={{ ...editProduct()!, info_note: "Old note" }}
        onSuccess={vi.fn()}
      />,
      { wrapper: makeWrapper() },
    )
    const note = await screen.findByLabelText(/info note/i)
    expect(note).toHaveValue("Old note")
    expect(note).toHaveAttribute("maxLength", "500")

    await user.clear(note)
    await user.click(screen.getByRole("button", { name: /save changes/i }))

    await waitFor(() => expect(mockUpdateProduct).toHaveBeenCalledOnce())
    expect(mockUpdateProduct.mock.calls[0]?.[0].requestBody).toMatchObject({
      info_note: null,
    })
  })

  it("does not submit a product with an empty category", async () => {
    const user = userEvent.setup()
    render(
      <ProductForm
        defaultValues={{ ...editProduct()!, category: "" }}
        onSuccess={vi.fn()}
      />,
      { wrapper: makeWrapper() },
    )

    await user.click(
      await screen.findByRole("button", { name: /save changes/i }),
    )

    expect(await screen.findByText("Category is required")).toBeInTheDocument()
    expect(mockUpdateProduct).not.toHaveBeenCalled()
  })

  it("does NOT render an Attendee Type / attendee_category input for ticket products", async () => {
    render(<ProductForm onSuccess={vi.fn()} />, { wrapper: makeWrapper() })

    await waitFor(() => screen.getByPlaceholderText(/product name/i), {
      timeout: 3000,
    })

    // The form must not expose an "Attendee Type" select or label
    expect(screen.queryByText(/attendee type/i)).toBeNull()
    expect(screen.queryByText(/who can purchase this ticket/i)).toBeNull()
  })

  it("renders a requires_check_in toggle switch", async () => {
    render(<ProductForm onSuccess={vi.fn()} />, { wrapper: makeWrapper() })

    await waitFor(() => screen.getByPlaceholderText(/product name/i), {
      timeout: 3000,
    })

    // A switch/checkbox for requires_check_in should be present
    const toggle =
      document.querySelector('[id="requires_check_in"]') ??
      screen.queryByRole("switch", {
        name: /requires check.in|check.in|scanning/i,
      })
    expect(toggle).not.toBeNull()
  })

  it("requires_check_in defaults to true when category is ticket", async () => {
    render(<ProductForm onSuccess={vi.fn()} />, { wrapper: makeWrapper() })

    await waitFor(() => screen.getByPlaceholderText(/product name/i), {
      timeout: 3000,
    })

    // Default category is ticket — requires_check_in should default to checked
    const toggle = document.querySelector<HTMLButtonElement>(
      '[id="requires_check_in"]',
    )
    if (toggle) {
      // Switch component uses data-state=checked/unchecked
      expect(toggle.getAttribute("data-state")).toBe("checked")
    } else {
      // Fallback: find by aria-checked
      const checkbox = screen.queryByRole("switch")
      expect(checkbox?.getAttribute("aria-checked")).toBe("true")
    }
  })

  it("create payload includes requires_check_in field", async () => {
    const user = userEvent.setup()

    mockCreateProduct.mockResolvedValue({
      id: "product-new",
      name: "My Ticket",
      price: "50.00",
      category: "ticket",
      slug: "my-ticket",
      is_active: true,
      exclusive: false,
      popup_id: "popup-1",
      insurance_eligible: false,
    } as Awaited<ReturnType<typeof ProductsService.createProduct>>)

    render(<ProductForm onSuccess={vi.fn()} />, { wrapper: makeWrapper() })

    await waitFor(() => screen.getByPlaceholderText(/product name/i))
    await user.type(screen.getByPlaceholderText(/product name/i), "My Ticket")

    const priceInput = screen.getByPlaceholderText("100.00")
    await user.type(priceInput, "50")

    await user.click(screen.getByRole("button", { name: /create product/i }))

    await waitFor(() => {
      expect(mockCreateProduct).toHaveBeenCalledWith(
        expect.objectContaining({
          requestBody: expect.objectContaining({
            requires_check_in: expect.any(Boolean),
          }),
        }),
      )
    })
  })
})
