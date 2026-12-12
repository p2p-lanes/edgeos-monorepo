import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it, vi } from "vitest"

import { TimezoneCombobox } from "./TimezoneCombobox"

function setup(value: string, disabled = false) {
  const onChange = vi.fn()
  render(
    <TimezoneCombobox value={value} onChange={onChange} disabled={disabled} />,
  )
  return { onChange, user: userEvent.setup() }
}

const trigger = () => screen.getByRole("combobox", { name: "Default timezone" })
const search = () =>
  screen.getByPlaceholderText("Search city, country or GMT offset…")

// Opening the picker renders every IANA zone (~400 rows), which jsdom does
// slowly; on a busy CI runner that alone can pass the default 5s.
describe("TimezoneCombobox", { timeout: 20_000 }, () => {
  it("shows the current zone and its offset on the trigger", () => {
    setup("Europe/Madrid")
    expect(trigger()).toHaveTextContent(/^Europe\/Madrid \(GMT[+-]\d/)
  })

  it("emits the zone the operator picks after searching a country", async () => {
    const { onChange, user } = setup("UTC")

    await user.click(trigger())
    // One input event: typing filters the full zone list on every keystroke.
    await user.click(search())
    await user.paste("spain")
    await user.click(
      await screen.findByText("Madrid · Spain", undefined, { timeout: 10_000 }),
    )

    expect(onChange).toHaveBeenCalledWith("Europe/Madrid")
  })

  it("finds a zone the old hardcoded list never offered", async () => {
    const { onChange, user } = setup("UTC")

    await user.click(trigger())
    // One input event: typing filters the full zone list on every keystroke.
    await user.click(search())
    await user.paste("nairobi")
    await user.click(
      await screen.findByText("Nairobi · Kenya", undefined, {
        timeout: 10_000,
      }),
    )

    expect(onChange).toHaveBeenCalledWith("Africa/Nairobi")
  })

  it("keeps a zone it does not list selectable on the trigger", () => {
    setup("Foo/Bar")
    expect(trigger()).toHaveTextContent("Foo/Bar")
  })

  it("resolves a historical id onto the zone it lists", () => {
    setup("Asia/Calcutta")
    expect(trigger()).toHaveTextContent(/^Asia\/Kolkata/)
  })

  it("says so when nothing matches", async () => {
    const { user } = setup("UTC")

    await user.click(trigger())
    // One input event: typing filters the full zone list on every keystroke.
    await user.click(search())
    await user.paste("zzzz")

    expect(
      await screen.findByText("No timezone matches that search.", undefined, {
        timeout: 10_000,
      }),
    ).toBeVisible()
  })

  it("cannot be opened in read-only mode", () => {
    setup("UTC", true)
    expect(trigger()).toBeDisabled()
  })
})
