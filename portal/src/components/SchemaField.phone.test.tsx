import { SchemaField } from "@edgeos/shared-form-ui"
import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

describe("SchemaField phone", () => {
  it("keeps the label in place while the phone input loads", async () => {
    // PhoneInputForm geolocates the default country; keep tests offline.
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.reject(new Error("offline"))),
    )
    const { container } = render(
      <SchemaField
        name="phone"
        field={{ type: "phone", label: "Phone", required: true }}
        value=""
        onChange={vi.fn()}
      />,
    )

    // The phone library loads on demand; the label is there from the start.
    expect(screen.getByText("Phone")).toBeTruthy()
    expect(container.querySelector("[aria-busy='true']")).not.toBeNull()

    expect(await screen.findByRole("textbox")).toBeTruthy()
    expect(container.querySelector("[aria-busy='true']")).toBeNull()
  })
})
