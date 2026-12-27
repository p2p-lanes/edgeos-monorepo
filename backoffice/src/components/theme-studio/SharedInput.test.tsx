import { Input, SchemaField } from "@edgeos/shared-form-ui"
import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

describe("Shared form input theme hook", () => {
  it("exposes the input selector on schema-generated buyer fields", () => {
    render(
      <SchemaField
        name="email"
        field={{ type: "email", label: "Email", required: true }}
        value=""
        onChange={vi.fn()}
      />,
    )

    expect(screen.getByRole("textbox")).toHaveAttribute(
      "data-edgeos-part",
      "input",
    )
  })

  it("allows an explicit selector to override the default", () => {
    render(<Input data-edgeos-part="search" />)
    expect(screen.getByRole("textbox")).toHaveAttribute(
      "data-edgeos-part",
      "search",
    )
  })
})
