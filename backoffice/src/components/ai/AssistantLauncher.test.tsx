import { fireEvent, render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"
import { AssistantLauncher } from "./AssistantLauncher"

vi.mock("./AIAssistant", () => ({
  AIAssistant: ({ defaultOpen }: { defaultOpen?: boolean }) => (
    <div role="dialog" aria-label="EdgeOS Assistant">
      {defaultOpen ? "open" : "closed"}
    </div>
  ),
}))

describe("AssistantLauncher", () => {
  it("shows the launcher without loading the assistant", () => {
    render(<AssistantLauncher />)

    expect(screen.getByRole("button", { name: "Ask EdgeOS" })).toBeVisible()
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  })

  it("loads the assistant on click and mounts it open", async () => {
    render(<AssistantLauncher />)

    fireEvent.click(screen.getByRole("button", { name: "Ask EdgeOS" }))

    const panel = await screen.findByRole("dialog", {
      name: "EdgeOS Assistant",
    })
    expect(panel).toHaveTextContent("open")
  })
})
