import { describe, expect, it } from "vitest"
// The backend validates and expands presets from this JSON copy.
import backendPresets from "../../../backend/app/api/shared/theme_presets.json"
import { THEME_PRESETS } from "./presets"

describe("preset parity with the backend", () => {
  it("ships the same presets with the same tokens", () => {
    const frontend = Object.fromEntries(
      THEME_PRESETS.map((preset) => [preset.id, preset.config]),
    )
    expect(backendPresets).toEqual(frontend)
  })
})
