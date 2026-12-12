import { renderHook, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { FormFieldsService } from "@/client"
import { TestQueryProvider } from "@/test/query"
import { useApplicationSchema } from "./useApplicationSchema"

vi.mock("@/client", () => ({
  FormFieldsService: {
    getPortalApplicationSchema: vi.fn().mockResolvedValue({
      base_fields: {},
      custom_fields: {},
      sections: [],
    }),
  },
}))

describe("useApplicationSchema", () => {
  beforeEach(() => vi.clearAllMocks())

  it("omits salesFlowId when not provided (default-flow resolution unchanged)", async () => {
    const getPortalApplicationSchema = vi.mocked(
      FormFieldsService.getPortalApplicationSchema,
    )

    renderHook(() => useApplicationSchema("popup-1"), {
      wrapper: TestQueryProvider,
    })

    await waitFor(() => {
      expect(getPortalApplicationSchema).toHaveBeenCalledWith({
        popupId: "popup-1",
      })
    })
  })

  it("forwards salesFlowId when an explicit flow is targeted", async () => {
    const getPortalApplicationSchema = vi.mocked(
      FormFieldsService.getPortalApplicationSchema,
    )

    renderHook(() => useApplicationSchema("popup-1", "flow-vip"), {
      wrapper: TestQueryProvider,
    })

    await waitFor(() => {
      expect(getPortalApplicationSchema).toHaveBeenCalledWith({
        popupId: "popup-1",
        salesFlowId: "flow-vip",
      })
    })
  })

  it("does not request a default schema while flow resolution is pending", () => {
    const getPortalApplicationSchema = vi.mocked(
      FormFieldsService.getPortalApplicationSchema,
    )

    renderHook(() => useApplicationSchema("popup-1", null), {
      wrapper: TestQueryProvider,
    })

    expect(getPortalApplicationSchema).not.toHaveBeenCalled()
  })
})
