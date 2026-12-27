import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"
import { Input } from "./input"

describe("Input", () => {
  it("exposes the input Custom CSS hook", () => {
    render(<Input aria-label="Email" />)

    expect(screen.getByLabelText("Email").dataset.edgeosPart).toBe("input")
  })

  it("lets a caller override the hook", () => {
    render(<Input aria-label="Search" data-edgeos-part="search" />)

    expect(screen.getByLabelText("Search").dataset.edgeosPart).toBe("search")
  })
})
