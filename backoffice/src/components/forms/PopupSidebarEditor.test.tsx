import { render, screen, within } from "@testing-library/react"
import userEvent, { type UserEvent } from "@testing-library/user-event"
import { useState } from "react"
import { describe, expect, it } from "vitest"
import {
  type PopupSidebarConfig,
  PopupSidebarEditor,
} from "./PopupSidebarEditor"

function SidebarEditorHarness() {
  const [config, setConfig] = useState<PopupSidebarConfig | null>(null)
  return (
    <PopupSidebarEditor value={config} onChange={setConfig} disabled={false} />
  )
}

describe("PopupSidebarEditor", () => {
  it("adds an external-link section and lets its title and link be edited", async () => {
    const user = userEvent.setup()
    render(<SidebarEditorHarness />)

    await user.click(screen.getByRole("button", { name: "Add section" }))
    const sectionTitles = screen.getAllByRole("textbox", {
      name: "Section title",
    })
    const externalTitle = sectionTitles[sectionTitles.length - 1]
    const externalSection = externalTitle.closest("li")
    if (!externalSection) throw new Error("External section is missing")
    await user.clear(externalTitle)
    await user.type(externalTitle, "More information")
    await user.type(
      within(externalSection).getByRole("textbox", { name: "New link name" }),
      "Venue",
    )
    await user.type(
      within(externalSection).getByRole("textbox", { name: "New link URL" }),
      "https://example.com",
    )
    await user.click(
      within(externalSection).getByRole("button", { name: "Add link" }),
    )

    expect(screen.getByDisplayValue("More information")).toBeTruthy()
    expect(screen.getByDisplayValue("Venue")).toBeTruthy()
    expect(screen.getByDisplayValue("https://example.com")).toBeTruthy()
  })

  it("puts Home outside sections at the top and lets Tracks be hidden", async () => {
    const user = userEvent.setup()
    const { container } = render(<SidebarEditorHarness />)

    await user.click(
      screen.getByRole("button", { name: "Remove Home from section" }),
    )
    await user.click(
      screen.getByRole("button", { name: "Add Home at top level" }),
    )
    for (let step = 0; step < 3; step += 1) {
      await user.click(screen.getByRole("button", { name: "Move home up" }))
    }

    expect(
      container.querySelector("ol")?.firstElementChild?.textContent,
    ).toContain("Home")

    const tracks = screen.getByRole("checkbox", { name: "Tracks" })
    expect(tracks).toBeChecked()
    await user.click(tracks)
    expect(tracks).not.toBeChecked()
  })

  it("lists Agentic access as its own menu option, not an Events toggle", () => {
    render(<SidebarEditorHarness />)

    expect(
      screen.queryByRole("checkbox", { name: "Agentic access" }),
    ).toBeNull()
    expect(
      screen.getByRole("button", {
        name: "Remove Agentic access from section",
      }),
    ).toBeTruthy()
  })
})

describe("PopupSidebarEditor links", () => {
  const addLink = async (
    user: UserEvent,
    section: HTMLElement,
    label: string,
    url: string,
  ) => {
    await user.type(
      within(section).getByRole("textbox", { name: "New link name" }),
      label,
    )
    await user.type(
      within(section).getByRole("textbox", { name: "New link URL" }),
      url,
    )
    await user.click(within(section).getByRole("button", { name: "Add link" }))
  }

  const addSection = async (user: UserEvent) => {
    await user.click(screen.getByRole("button", { name: "Add section" }))
    const titles = screen.getAllByRole("textbox", { name: "Section title" })
    const section = titles[titles.length - 1].closest("li")
    if (!section) throw new Error("Section is missing")
    return section
  }

  it("rejects an invalid new link and explains why", async () => {
    const user = userEvent.setup()
    render(<SidebarEditorHarness />)
    const section = await addSection(user)

    await user.click(within(section).getByRole("button", { name: "Add link" }))
    expect(within(section).getByText("Enter a link name.")).toBeTruthy()
    expect(within(section).getByText("Enter a URL.")).toBeTruthy()

    await addLink(user, section, "Venue", "http://example.com")
    expect(
      within(section).getByText("Enter a full URL starting with https://."),
    ).toBeTruthy()
    expect(
      within(section).queryByRole("textbox", { name: "Link URL for Venue" }),
    ).toBeNull()
  })

  it("flags invalid edits to an existing link", async () => {
    const user = userEvent.setup()
    render(<SidebarEditorHarness />)
    const section = await addSection(user)
    await addLink(user, section, "Venue", "https://example.com")

    const url = within(section).getByRole("textbox", {
      name: "Link URL for Venue",
    })
    await user.clear(url)
    await user.type(url, "https://user:pw@example.com")
    expect(url).toHaveAttribute("aria-invalid", "true")
    expect(
      within(section).getByText("URL can't include a username or password."),
    ).toBeTruthy()
  })

  it("sets an icon and reorders links within a section", async () => {
    const user = userEvent.setup()
    render(<SidebarEditorHarness />)
    const section = await addSection(user)
    await addLink(user, section, "First", "https://one.example")
    await addLink(user, section, "Second", "https://two.example")

    await user.selectOptions(
      within(section).getByRole("combobox", { name: "Icon for Second" }),
      "Map pin",
    )
    await user.click(
      within(section).getByRole("button", { name: "Move Second up" }),
    )

    const names = within(section)
      .getAllByRole("textbox", { name: /^Link name for / })
      .map((input) => (input as HTMLInputElement).value)
    expect(names).toEqual(["Second", "First"])
    expect(
      within(section).getByRole("combobox", { name: "Icon for Second" }),
    ).toHaveValue("map-pin")
    expect(
      within(section).getByRole("button", { name: "Move Second up" }),
    ).toBeDisabled()
  })
})
