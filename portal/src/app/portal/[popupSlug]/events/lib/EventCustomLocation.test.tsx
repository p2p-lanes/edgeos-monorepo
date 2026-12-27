import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"
import { EventCustomLocation } from "./EventCustomLocation"

describe("EventCustomLocation", () => {
  it("links to the map when there is one", () => {
    render(<EventCustomLocation name="Hall" url="https://maps.test/hall" />)
    expect(screen.getByRole("link").getAttribute("href")).toBe(
      "https://maps.test/hall",
    )
  })

  it("shows only the name when there is no link", () => {
    render(<EventCustomLocation name="Hall" url={null} />)
    expect(screen.getByText("Hall")).toBeTruthy()
    expect(screen.queryByRole("link")).toBeNull()
  })
})
