import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { useState } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { StudioColorField } from "./StudioColorField"

afterEach(cleanup)

describe("StudioColorField", () => {
  it("allows typing partial hex values in the popover and commits on valid hex, Enter, or blur", () => {
    const onChangeSpy = vi.fn()

    function Harness() {
      const [color, setColor] = useState("#18181b")
      return (
        <StudioColorField
          label="Primary"
          value={color}
          onChange={(next, opts) => {
            onChangeSpy(next, opts)
            setColor(next)
          }}
        />
      )
    }

    render(<Harness />)

    // Open popover
    fireEvent.click(
      screen.getByRole("button", { name: "Pick color for Primary" }),
    )
    const hexInput = screen.getByLabelText(
      "Primary hex color",
    ) as HTMLInputElement
    expect(hexInput.value).toBe("#18181b")

    // Typing a partial hex keeps local input state editable without committing invalid color
    fireEvent.change(hexInput, { target: { value: "#f86" } })
    expect(hexInput.value).toBe("#f86")
    expect(onChangeSpy).not.toHaveBeenCalled()

    // Completing a full 6-digit hex commits immediately with mergeKey
    fireEvent.change(hexInput, { target: { value: "#f86429" } })
    expect(hexInput.value).toBe("#f86429")
    expect(onChangeSpy).toHaveBeenLastCalledWith("#f86429", {
      mergeKey: "color:Primary",
    })

    // 3-digit hex commits and expands on Enter
    onChangeSpy.mockClear()
    fireEvent.change(hexInput, { target: { value: "#abc" } })
    expect(onChangeSpy).not.toHaveBeenCalled()
    fireEvent.keyDown(hexInput, { key: "Enter" })
    expect(onChangeSpy).toHaveBeenCalledWith("#aabbcc", {
      mergeKey: "color:Primary",
    })
    expect(hexInput.value).toBe("#aabbcc")

    // Invalid partial input reverts to current valid hex on blur
    onChangeSpy.mockClear()
    fireEvent.change(hexInput, { target: { value: "#zz" } })
    expect(hexInput.value).toBe("#zz")
    fireEvent.blur(hexInput)
    expect(onChangeSpy).not.toHaveBeenCalled()
    expect(hexInput.value).toBe("#aabbcc")
  })
})
